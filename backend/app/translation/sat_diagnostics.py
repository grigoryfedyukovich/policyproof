"""Independent SAT diagnostics for recorded formula candidates.

No policy translation, evaluator access, runtime answer promotion or model calls.
Literal formulas, local slices and completion hypotheses are explicit variants.
"""

import hashlib
import json
from fractions import Fraction

import z3


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def refs(node):
    if not isinstance(node, dict):
        return set()
    out = {node["symbol_id"]} if node.get("op") == "ref" else set()
    for k in ("arg", "left", "right", "antecedent", "consequent"):
        out |= refs(node.get(k))
    for child in node.get("args", []):
        out |= refs(child)
    return out


def boolean(value):
    return {"op": "bool", "bool_value": value}


def conjunction(args):
    return {"op": "and", "args": list(args)}


def negate(arg):
    return {"op": "not", "arg": arg}


def implies(left, right):
    return {"op": "implies", "antecedent": left, "consequent": right}


def evaluate(node, assignment, enums=None, groups=None):
    """A separate Python interpreter, used to check every returned witness."""
    op = node["op"]
    if op == "ref":
        return assignment[node["symbol_id"]]
    if op == "bool":
        return node["bool_value"]
    if op == "int":
        return node["int_value"]
    if op == "real":
        value = node["real_value"]
        return Fraction(value["numerator"], value["denominator"])
    if op == "enum":
        return enums[node["enum_id"]][node["enum_member"]]
    if op == "not":
        return not evaluate(node["arg"], assignment, enums, groups)
    if op == "and":
        return all(evaluate(a, assignment, enums, groups) for a in node["args"])
    if op == "or":
        return any(evaluate(a, assignment, enums, groups) for a in node["args"])
    if op == "implies":
        return not evaluate(node["antecedent"], assignment, enums, groups) or evaluate(
            node["consequent"], assignment, enums, groups
        )
    if op in ("forall", "exists"):
        group = groups[node["group_id"]]
        values = []
        for member in group["members"]:
            known = dict(member.get("values", []))
            values.append(
                known[node["attribute"]]
                if node["attribute"] in known
                else assignment[
                    "@group:"
                    + json.dumps([node["group_id"], member["member_id"], node["attribute"]])
                ]
            )
        return all(values) if op == "forall" else any(values)
    if op in ("add", "mul"):
        values = [evaluate(x, assignment, enums, groups) for x in node["args"]]
        result = 0 if op == "add" else 1
        for v in values:
            result = result + v if op == "add" else result * v
        return result
    a, b = (
        evaluate(node["left"], assignment, enums, groups),
        evaluate(node["right"], assignment, enums, groups),
    )
    if op == "eq":
        return a == b
    if op == "ne":
        return a != b
    if op == "lt":
        return a < b
    if op == "le":
        return a <= b
    if op == "gt":
        return a > b
    if op == "ge":
        return a >= b
    if op == "sub":
        return a - b
    if op == "div":
        if b == 0:
            raise ValueError("Independent witness check refuses division by zero")
        return Fraction(a) / Fraction(b)
    raise ValueError("Unsupported expression: " + op)


class Logic:
    def __init__(self, formula, timeout_ms=500):
        self.formula = formula
        self.timeout_ms = timeout_ms
        self.symbols = {}
        self.sorts = {}
        self.base = []
        self.enums = {
            d["enum_id"]: {m: i for i, m in enumerate(d["members"])}
            for d in formula["declarations"]
            if d.get("kind") == "enum"
        }
        self.groups = {g["group_id"]: g for g in formula.get("group_instantiations", [])}
        for d in formula["declarations"]:
            if d.get("kind", "symbol") != "symbol":
                continue
            sid = d["symbol_id"]
            if sid in self.symbols:
                raise ValueError("Duplicate declaration: " + sid)
            sort = d["sort"] if isinstance(d["sort"], str) else d["sort"]["kind"]
            name = json.dumps(["probe", sid])
            self.symbols[sid] = (
                z3.Bool(name)
                if sort == "Bool"
                else z3.Real(name)
                if sort == "Real"
                else z3.Int(name)
            )
            self.sorts[sid] = sort
            if sort not in {"Bool", "Int", "Real", "Enum"}:
                raise ValueError("Unknown sort: " + sort)
            if sort == "Enum":
                self.base.append(
                    z3.Or(
                        [self.symbols[sid] == v for v in self.enums[d["sort"]["enum_id"]].values()]
                    )
                )
            bounds = d.get("bounds")
            if bounds:
                for key, lower in [("minimum", True), ("maximum", False)]:
                    if bounds.get(key) is not None:
                        value = z3.RealVal(str(bounds[key]))
                        self.base.append(
                            self.symbols[sid] >= value if lower else self.symbols[sid] <= value
                        )
        self.rules = [(r["rule_id"], self.term(r["assertion"])) for r in formula["rules"]]
        if len({r[0] for r in self.rules}) != len(self.rules):
            raise ValueError("Duplicate rule identity")
        self.observed = self.term(formula["premise"])
        self.query = self.term(formula["query"])
        if (
            not z3.is_bool(self.query)
            or not z3.is_bool(self.observed)
            or any(not z3.is_bool(r) for _, r in self.rules)
        ):
            raise ValueError("Boolean rules, observations and query required")

    def term(self, node):
        op = node["op"]
        if op == "ref":
            return self.symbols[node["symbol_id"]]
        if op == "bool":
            return z3.BoolVal(node["bool_value"])
        if op == "int":
            return z3.IntVal(node["int_value"])
        if op == "real":
            v = node["real_value"]
            return z3.Q(v["numerator"], v["denominator"])
        if op == "enum":
            return z3.IntVal(self.enums[node["enum_id"]][node["enum_member"]])
        if op == "not":
            return z3.Not(self.term(node["arg"]))
        if op == "and":
            return z3.And([self.term(a) for a in node["args"]])
        if op == "or":
            return z3.Or([self.term(a) for a in node["args"]])
        if op == "implies":
            return z3.Implies(self.term(node["antecedent"]), self.term(node["consequent"]))
        if op in ("forall", "exists"):
            terms = []
            for member in self.groups[node["group_id"]]["members"]:
                known = dict(member.get("values", []))
                if node["attribute"] in known:
                    terms.append(z3.BoolVal(known[node["attribute"]]))
                else:
                    key = "@group:" + json.dumps(
                        [node["group_id"], member["member_id"], node["attribute"]]
                    )
                    if key not in self.symbols:
                        self.symbols[key] = z3.Bool(json.dumps(["probe", key]))
                        self.sorts[key] = "Bool"
                    terms.append(self.symbols[key])
            return z3.And(terms) if op == "forall" else z3.Or(terms)
        if op in ("add", "mul"):
            args = [self.term(a) for a in node["args"]]
            if op == "add":
                return z3.Sum(args)
            result = z3.IntVal(1)
            for a in args:
                result = result * a
            return result
        a, b = self.term(node["left"]), self.term(node["right"])
        if op == "eq":
            return a == b
        if op == "ne":
            return a != b
        if op == "lt":
            return a < b
        if op == "le":
            return a <= b
        if op == "gt":
            return a > b
        if op == "ge":
            return a >= b
        if op == "sub":
            return a - b
        if op == "div":
            return (z3.ToReal(a) if z3.is_int(a) else a) / (z3.ToReal(b) if z3.is_int(b) else b)
        raise ValueError("Unsupported expression: " + op)

    def check(self, *extras, rules=True, witness=False):
        solver = z3.Solver()
        solver.set(timeout=self.timeout_ms)
        solver.add(*self.base)
        if rules:
            for i, (rid, assertion) in enumerate(self.rules):
                solver.assert_and_track(assertion, z3.Bool(json.dumps(["probe-core", i, rid])))
        solver.add(*extras)
        result = solver.check()
        data = {"status": str(result)}
        if result == z3.unsat and rules:
            core = {str(x) for x in solver.unsat_core()}
            data["rule_core"] = [
                rid
                for i, (rid, _) in enumerate(self.rules)
                if str(z3.Bool(json.dumps(["probe-core", i, rid]))) in core
            ]
        if result == z3.sat and witness:
            model = solver.model()
            assignment = {}
            for sid, v in self.symbols.items():
                value = model.eval(v, model_completion=True)
                if z3.is_bool(v):
                    assignment[sid] = z3.is_true(value)
                elif z3.is_int_value(value):
                    assignment[sid] = value.as_long()
                elif z3.is_rational_value(value):
                    assignment[sid] = Fraction(
                        value.numerator_as_long(), value.denominator_as_long()
                    )
                else:
                    raise ValueError(f"Cannot verify a non-rational witness for {sid}")
            for r in self.formula["rules"]:
                if rules and not evaluate(r["assertion"], assignment, self.enums, self.groups):
                    raise ValueError("Independent rule witness check failed")
            # Check observations only if this query actually included them.
            data["model"] = {
                k: str(v) if isinstance(v, Fraction) else v for k, v in assignment.items()
            }
            data["query_value"] = evaluate(
                self.formula["query"], assignment, self.enums, self.groups
            )
            data["observation_value"] = evaluate(
                self.formula["premise"], assignment, self.enums, self.groups
            )
            data["independent_rules_witness_check"] = True
        return data


def probe(formula, *, timeout_ms=500, support=True):
    try:
        if not refs(formula["query"]):
            raise ValueError("No nonconstant query to test")
        logic = Logic(formula, timeout_ms)
        source = logic.check()
        facts = logic.check(logic.observed, rules=False)
        joint = logic.check(logic.observed)
        yes = logic.check(logic.observed, logic.query, witness=True)
        no = logic.check(logic.observed, z3.Not(logic.query), witness=True)
        finding = (
            "INCONSISTENT"
            if joint["status"] == "unsat"
            else "UNKNOWN"
            if "unknown" in [joint["status"], yes["status"], no["status"]]
            else "ENTAILED"
            if no["status"] == "unsat"
            else "REFUTED"
            if yes["status"] == "unsat"
            else "OPEN"
        )
        for answer, result in [("yes", yes), ("no", no)]:
            if result["status"] == "sat":
                if result["observation_value"] is not True:
                    raise ValueError(f"{answer} witness does not satisfy the submitted premise")
                if result["query_value"] is not (answer == "yes"):
                    raise ValueError(f"{answer} witness does not satisfy the signed query")
        data = {
            "status": "COMMITTED" if finding in {"ENTAILED", "REFUTED"} else "ABSTAIN",
            "answer": "yes"
            if finding == "ENTAILED"
            else "no"
            if finding == "REFUTED"
            else "abstain",
            "finding": finding,
            "source": source,
            "observations": facts,
            "joint": joint,
            "yes": yes,
            "no": no,
            "formula_sha256": fingerprint(formula),
            "candidate_only": True,
        }
        if support:
            outputs = [logic.symbols[s] for s in formula.get("outputs", []) if s in logic.symbols]
            theory = z3.And(*logic.base, *[r for _, r in logic.rules])
            existence = z3.Exists(outputs, theory) if outputs else theory
            region = {}
            for label, target in [("yes", logic.query), ("no", z3.Not(logic.query))]:
                forced = (
                    z3.ForAll(outputs, z3.Implies(theory, target))
                    if outputs
                    else z3.Implies(theory, target)
                )
                region[label] = logic.check(logic.observed, existence, forced, rules=False)[
                    "status"
                ]
            data["factual_completion_support"] = region
        return data
    except (KeyError, ValueError, TypeError, z3.Z3Exception, AssertionError) as e:
        return {
            "status": "ERROR",
            "answer": "abstain",
            "finding": "UNEXECUTABLE",
            "error": str(e),
            "formula_sha256": fingerprint(formula),
            "candidate_only": True,
        }


def local_slice(formula):
    selected = refs(formula["query"])
    keep = set()
    while True:
        before = set(selected)
        for i, r in enumerate(formula["rules"]):
            used = refs(r["assertion"])
            # Keep constant FALSE constraints: they affect every component.
            if not used or selected & used:
                keep.add(i)
                selected |= used
        if selected == before:
            break
    return {
        **formula,
        "rules": [r for i, r in enumerate(formula["rules"]) if i in keep],
        "variant": "query_component",
        "omitted_rule_ids": [r["rule_id"] for i, r in enumerate(formula["rules"]) if i not in keep],
    }


def completion(formula):
    """Explicitly speculative: add C=>H for a normative H=>C requirement."""
    outputs = set(formula.get("outputs", []))
    additions = []
    for r in formula["rules"]:
        a = r["assertion"]
        if a["op"] != "implies":
            continue
        h, c = a["antecedent"], a["consequent"]
        if h.get("op") != "ref" or h["symbol_id"] not in outputs:
            continue
        if not refs(c) or refs(c) & outputs:
            continue
        additions.append(
            {
                "rule_id": "completion:" + r["rule_id"],
                "assertion": implies(c, h),
                "hypothesis": "Treat stated necessary criteria as sufficient; requires source calibration, not a proof of English completeness.",
            }
        )
    return {
        **formula,
        "rules": [*formula["rules"], *additions],
        "variant": "criteria_completion",
        "completion_rule_ids": [r["rule_id"] for r in additions],
    }


def from_module(module, premise, query, groups=()):
    rules = []
    for r in module["rules"]:
        guard = r.get("guard") or boolean(True)
        exceptions = r.get("exceptions", [])
        applicability = conjunction([guard, negate({"op": "or", "args": exceptions})])
        rules.append(
            {
                "rule_id": r["rule_id"],
                "assertion": r["assertion"]
                if guard.get("op") == "bool" and guard.get("bool_value") is True and not exceptions
                else implies(applicability, r["assertion"]),
            }
        )
    outputs = [
        d["symbol_id"]
        for d in module["declarations"]
        if d.get("kind") == "symbol"
        and (d.get("modality") or d["symbol_id"].startswith(("may_", "must_", "can_")))
    ]
    return {
        "declarations": module["declarations"],
        "rules": rules,
        "premise": premise,
        "query": query,
        "outputs": outputs,
        "group_instantiations": groups,
        "variant": "literal_module",
    }


def from_typed(policy, goal, premise=None, *, guarded=False):
    conditions = {}
    kinds = {s["symbol_id"]: s["kind"] for s in policy["symbols"]}
    for r in policy["rules"]:
        h = r["head"]
        sid = h["symbol_id"] if h["op"] == "ref" else h["arg"]["symbol_id"]
        if r["relation"] in ("necessary", "equivalent") and kinds[sid] != "fact":
            conditions.setdefault(fingerprint(h), []).append(r["condition"])
    rules = []
    for r in policy["rules"]:
        c, h = r["condition"], r["head"]
        sid = h["symbol_id"] if h["op"] == "ref" else h["arg"]["symbol_id"]
        if guarded and r["relation"] == "sufficient" and kinds[sid] != "fact":
            c = conjunction([c, *conditions.get(fingerprint(h), [])])
        assertion = (
            implies(c, h)
            if r["relation"] == "sufficient"
            else implies(h, c)
            if r["relation"] == "necessary"
            else {"op": "eq", "left": c, "right": h}
        )
        rules.append(
            {"rule_id": r["rule_id"], "assertion": assertion, "source_relation": r["relation"]}
        )
    declarations = [
        {
            "kind": "symbol",
            "symbol_id": s["symbol_id"],
            "name": s["symbol_id"],
            "description": s["description"],
            "sort": s.get("sort", "Bool"),
        }
        for s in policy["symbols"]
    ]
    defined = set().union(*(refs(r["head"]) for r in policy["rules"])) if policy["rules"] else set()
    outputs = [
        s["symbol_id"]
        for s in policy["symbols"]
        if s["kind"] != "fact" or s["symbol_id"] in defined
    ]
    return {
        "declarations": declarations,
        "rules": rules,
        "premise": premise or boolean(True),
        "query": goal["query"],
        "outputs": outputs,
        "group_instantiations": [],
        "variant": "guarded_grants" if guarded else "literal_source_rules",
    }


def coherent(formula):
    """Independent construction of legacy exact-action ban exclusions."""
    families = {}
    for d in formula["declarations"]:
        if d.get("kind", "symbol") != "symbol":
            continue
        sort = d["sort"] if isinstance(d["sort"], str) else d["sort"]["kind"]
        if sort != "Bool":
            continue
        sid = d["symbol_id"]
        modality, action = d.get("modality"), d.get("action_id")
        if not modality or not action:
            for prefix, mod in [
                ("must_not_", "must_not"),
                ("must_", "must"),
                ("may_", "may"),
                ("can_", "may"),
            ]:
                if sid.lower().startswith(prefix):
                    modality, action = mod, sid[len(prefix) :]
                    break
        if modality and action:
            families.setdefault(action, {}).setdefault(modality, []).append(sid)
    rules = list(formula["rules"])
    for _action, modalities in sorted(families.items()):
        for ban in modalities.get("must_not", []):
            for mod in ("may", "must"):
                for positive in modalities.get(mod, []):
                    rules.append(
                        {
                            "rule_id": "coherence:" + ban + ":" + positive,
                            "assertion": implies(
                                {"op": "ref", "symbol_id": ban},
                                negate({"op": "ref", "symbol_id": positive}),
                            ),
                        }
                    )
    return {**formula, "rules": rules, "variant": "legacy_coherence"}
