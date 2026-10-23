"""Isolated filling tasks and source-annotated development acceptance checks.

Emission reads PUBLIC inputs only. References are opened only by the scorer.
Fixture controls never count as a measured model improvement. Nothing here
changes ordinary release gates or repairs a returned translation.
"""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import itertools
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

import z3
from app.compiler.z3_compiler import compile_expr, compile_policy, decode_model
from app.documents.normalization import normalize_document, normalize_text
from app.dsl.ast import Claim, Expr, PolicyModule
from app.llm import services
from app.llm.car_document import whole_policy_document
from app.llm.frontend_review import audit_car
from app.llm.schemas import AtomListEnvelope
from app.policy_builder.relation_rules import default_condition_id
from app.verifier.verification import verify_claim
from pydantic import BaseModel, ConfigDict, Field

from bench import arc_bench as arc
from bench.b0plus_local_eval import source_files


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def implementation():
    return {name: sha(ROOT / name) for name in source_files()}


def source(policy):
    return whole_policy_document(normalize_document(policy["text"], source_name=policy["id"]))


@contextlib.contextmanager
def phase2_contract(contract):
    """Sequential evaluation adapter; never changes a production process."""
    before = arc.build_premise_prompt, arc.build_question_prompt
    if contract == "previous":
        arc.build_premise_prompt = lambda **_: (ROOT / "evals/translation_acceptance/previous_scenario_prompt.txt").read_text()
        arc.build_question_prompt = lambda **_: (ROOT / "evals/translation_acceptance/previous_question_prompt.txt").read_text()
    try:
        yield
    finally:
        arc.build_premise_prompt, arc.build_question_prompt = before


def validate_public(public):
    ids = [p["id"] for p in public["policies"]]
    items = [i["id"] for i in public["items"]]
    if len(set(ids)) != len(ids) or len(set(items)) != len(items):
        raise ValueError("duplicate policy/item IDs")
    if any(not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", x) for x in ids + items):
        raise ValueError("IDs must be safe local slugs")
    if any(i["policy_id"] not in ids for i in public["items"]):
        raise ValueError("item refers to unknown policy")
    if any(not p["text"].strip() for p in public["policies"]):
        raise ValueError("empty policy")


def load_run(path):
    run = read(path / "run.json")
    if sha(path / "public.json") != run["public_sha256"]:
        raise ValueError("public inputs changed after emission")
    if run["implementation"] != implementation():
        raise ValueError("implementation changed after emission; preserve this run and emit a new one")
    public = read(path / "public.json")
    validate_public(public)
    return run, public


def emit(public_path, output, contract):
    public = read(public_path)
    validate_public(public)
    if output.exists():
        raise ValueError("output already exists; use a new directory")
    output.mkdir(parents=True)
    shutil.copyfile(public_path, output / "public.json")
    original = services.CAR_LIST_PROMPT
    prompt = (ROOT / "evals/translation_acceptance/previous_car_prompt.txt").read_text() if contract == "previous" else original
    try:
        services.CAR_LIST_PROMPT = prompt
        for policy in public["policies"]:
            with contextlib.redirect_stdout(io.StringIO()):
                arc.emit_formalize_bundle(output / "car" / policy["id"], item_id=policy["id"],
                    document_title=policy["id"], document_url="source:" + policy["id"],
                    evidence_text=policy["text"], formalize_mode="car_monolithic",
                    proposal_id=policy["id"], known_labels=policy.get("known_labels"))
    finally:
        services.CAR_LIST_PROMPT = original
    run = {"version": "translation-acceptance-v1", "contract": contract,
           "implementation": implementation(),
           "public_sha256": sha(output / "public.json"),
           "car_prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
           "car_schema_sha256": hashlib.sha256(services.render_car_atom_list_json_schema().encode()).hexdigest(),
           "sealed_car": {}, "receipts": {},
           "prompt_hashes": {str(p.relative_to(output)): sha(p)
                             for p in output.glob("car/*/*.prompt.txt")}}
    write(output / "run.json", run)
    return {"CAR_tasks": len(public["policies"]), "measurement": "PENDING"}


def advance(path):
    run, public = load_run(path)
    outcomes = []
    for policy in public["policies"]:
        pid = policy["id"]
        car = path / "car" / pid
        if not arc._phase_filled(car / "formalize_car.json"):
            outcomes.append({"policy": pid, "status": "missing CAR fill"})
            continue
        prompt = car / "formalize_car.prompt.txt"
        if run["prompt_hashes"][str(prompt.relative_to(path))] != sha(prompt):
            raise ValueError("CAR prompt changed after emission")
        arc._verify_prompt_hash(car, "formalize_car", read(car / "manifest.json"))
        try:
            compile_car(policy, read(car / "formalize_car.json"))
        except (ValueError, arc.BenchConfigError) as error:
            outcomes.append({"policy": pid, "status": str(error)})
            continue
        doc = source(policy)
        digest = sha(car / "formalize_car.json")
        prior = run["sealed_car"].get(pid)
        if prior and prior != digest:
            raise ValueError("CAR changed after advance; create a new acceptance run")
        run["sealed_car"][pid] = digest
        for item in [x for x in public["items"] if x["policy_id"] == pid]:
            bundle = path / "items" / item["id"]
            bundle.mkdir(parents=True, exist_ok=True)
            if not (bundle / "manifest.json").exists():
                for name in ["formalize_car.json", "formalize_car.prompt.txt", "manifest.json"]:
                    shutil.copyfile(car / name, bundle / name)
            with contextlib.redirect_stdout(io.StringIO()) as captured:
                try:
                    with phase2_contract(run["contract"]):
                        arc.advance_frontier_bundle(bundle, item_id=item["id"], formalize_mode="car_monolithic",
                            scenario_text=item["scenario"], question_text=item["question"], proposal_id=pid,
                            document_id=doc.document_id, span_id=doc.spans[0].span_id, norm_doc=doc,
                            car_preflight="strict")
                    status = "advanced"
                except (ValueError, arc.BenchConfigError) as error:
                    status = str(error)
            (bundle / "advance.log").write_text(captured.getvalue())
            for prompt in bundle.glob("*.prompt.txt"):
                run["prompt_hashes"][str(prompt.relative_to(path))] = sha(prompt)
            outcomes.append({"item": item["id"], "status": status})
    write(path / "run.json", run)
    write(path / "advance.json", outcomes)
    return outcomes


def filled_paths(path, public):
    for policy in public["policies"]:
        yield path / "car" / policy["id"] / "formalize_car.json"
    for item in public["items"]:
        for phase in ["scenario", "question"]:
            yield path / "items" / item["id"] / (phase + ".json")


def record(path, kind, model_id):
    run, public = load_run(path)
    for reply in filled_paths(path, public):
        if reply.exists() and arc._phase_filled(reply):
            prompt = reply.with_suffix(".prompt.txt")
            run["receipts"][str(reply.relative_to(path))] = {
                "kind": kind, "model_id": model_id or "not recorded",
                "reply_sha256": sha(reply), "prompt_sha256": sha(prompt)}
    write(path / "run.json", run)
    return {"recorded_fills": len(run["receipts"])}


def compile_car(policy, raw):
    source_text = normalize_text(policy["text"])
    parsed = AtomListEnvelope.model_validate(raw)
    review = audit_car(source_text, [a.model_dump(exclude_none=True) for a in parsed.atoms],
        scope_definitions=[d.model_dump(exclude_none=True) for d in parsed.scope_definitions])
    if review["citation_errors"]:
        raise ValueError("citation preflight failed")
    parsed, _ = services.retain_quantitative_coverage_gaps(parsed, source_text)
    parsed, _ = services.apply_initial_car_safeguards(parsed, source_text)
    doc = source(policy)
    _, module = arc._compose_module_from_atoms(parsed, proposal_id=policy["id"],
        document_id=doc.document_id, span_id=doc.spans[0].span_id, norm_doc=doc)
    return module, parsed


def with_vocabulary(module, declarations):
    return PolicyModule(**{**module.model_dump(), "declarations": declarations})


def sat_witness(formula, compiled):
    solver = z3.Solver()
    solver.set(timeout=5000)
    solver.add(formula)
    result = solver.check()
    if result == z3.unknown:
        raise ValueError("acceptance comparison inconclusive: solver unknown")
    return decode_model(compiled, solver.model()) if result == z3.sat else None


def theory(module):
    compiled = compile_policy(module)
    formula = z3.And(compiled.all_constraints)
    pairs = [(a, z3.BoolVal(True)) for a in compiled.activations.values()]
    return z3.substitute(formula, *pairs) if pairs else formula, compiled


def equivalent_expr(left, right, module):
    compiled = compile_policy(module)
    a, b = compile_expr(Expr.model_validate(left), compiled.context), compile_expr(Expr.model_validate(right), compiled.context)
    # Do not condition expression equality on policy rules: an unconditional
    # permission must not make a wrong question target look equivalent to TRUE.
    return sat_witness(z3.Xor(a, b), compiled) is None


def compare_car(policy, reference, raw):
    expected, _ = compile_car(policy, reference["car"])
    actual, parsed = compile_car(policy, raw)
    expected_ids = {d.symbol_id for d in expected.declarations}
    extra = sorted({d.symbol_id for d in actual.declarations} - expected_ids)
    if extra:
        return {"passed": False, "error": "vocabulary differs from public glossary", "symbols": extra}, actual
    actual = with_vocabulary(actual, expected.declarations)
    lhs, compiled = theory(actual)
    rhs, _ = theory(expected)
    differences = {"candidate_allows_reference_forbids": sat_witness(z3.And(lhs, z3.Not(rhs)), compiled),
                   "reference_allows_candidate_forbids": sat_witness(z3.And(rhs, z3.Not(lhs)), compiled)}
    retained = [a.unsupported.text for a in parsed.atoms if a.unsupported]
    missing = [q for q in reference.get("required_unsupported_quotes", []) if not any(q in text for text in retained)]
    probes = []
    facts = reference.get("probe_facts", [])
    for values in itertools.product([True, False, None], repeat=len(facts)):
        parts = [Expr.ref(default_condition_id(f)) if value else Expr(op="not", arg=Expr.ref(default_condition_id(f)))
                 for f, value in zip(facts, values, strict=True) if value is not None]
        premise = Expr(op="and", args=parts) if parts else Expr.boolean(True)
        for target in reference.get("probe_targets", []):
            claim = Claim(claim_id="probe", source_text="Annotated development probe", premise=premise,
                          conclusion=Expr.ref(target))
            before = verify_claim(claim=claim, module=expected).finding.value
            after = verify_claim(claim=claim, module=actual).finding.value
            if before != after:
                probes.append({"facts": dict(zip(facts, values, strict=True)), "target": target,
                               "reference": before, "candidate": after})
    return {"passed": not extra and not missing and not probes and all(x is None for x in differences.values()),
            "counterexamples": differences, "missing_unsupported_quotes": missing,
            "probe_count": 3 ** len(facts) * len(reference.get("probe_targets", [])),
            "probe_differences": probes}, actual


class PhaseReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str
    translator_id: str
    policy_model_id: str
    policy_semantic_hash: str
    ambiguities: list[dict] = Field(default_factory=list)
    unsupported_fragments: list[dict] = Field(default_factory=list)


class ScenarioReply(PhaseReply):
    premise: Expr
    group_instantiations: list[dict] = Field(default_factory=list)


class QuestionReply(PhaseReply):
    question_kind: str
    matched: bool
    conclusion: Expr


def grounded_diagnostics(entries, source_text):
    """Diagnostics must identify actual source text and explain the limitation."""
    return all(isinstance(entry.get("text"), str) and entry["text"]
               and entry["text"] in source_text
               and isinstance(entry.get("reason"), str) and entry["reason"].strip()
               for entry in entries)


def scenario_diagnostics_match(reply, expected, source_text):
    # Private annotations identify text that this policy-only vocabulary cannot
    # assert. Retaining it is faithful translation, not ordinary answer release.
    required = expected.get("scenario_unsupported_quotes", [])
    actual = [entry.get("text") for entry in reply.unsupported_fragments]
    return (grounded_diagnostics(reply.unsupported_fragments, source_text)
            and all(quote in source_text for quote in required)
            and all(text in required for text in actual)
            and all(quote in actual for quote in required))


def check_phase(bundle, phase, expected, module):
    arc._verify_prompt_hash(bundle, phase, read(bundle / "manifest.json"))
    _, payload = arc._split_phase_prompt_file(bundle, phase)
    model = ScenarioReply if phase == "scenario" else QuestionReply
    reply = model.model_validate(read(bundle / (phase + ".json")))
    for field in ["translator_id", "policy_model_id", "policy_semantic_hash"]:
        if getattr(reply, field) != payload[field]:
            raise ValueError("stale " + phase + " identity")
    if reply.schema_version != "0.2":
        return False
    blocking = any(a.get("blocking", True) for a in reply.ambiguities)
    if phase == "scenario":
        return (not blocking and not reply.group_instantiations
                and scenario_diagnostics_match(reply, expected, payload["scenario"])
                and equivalent_expr(reply.premise.model_dump(), expected["premise"], module))
    same_target = equivalent_expr(reply.conclusion.model_dump(), expected["conclusion"], module)
    # A correctly unmatched question may explain its failure through either an
    # unsupported fragment or a blocking ambiguity. Neither is a committed answer.
    negative_diagnostics = reply.unsupported_fragments + [a for a in reply.ambiguities if a.get("blocking", True)]
    coverage = (not blocking and not reply.unsupported_fragments if expected["matched"] else
                bool(negative_diagnostics) and grounded_diagnostics(negative_diagnostics, payload["question"]))
    return same_target and coverage and reply.matched == expected["matched"] and reply.question_kind == expected["question_kind"]


def score(path, reference_path, stage="all"):
    run, public = load_run(path)
    reference = read(reference_path)
    if reference["public_sha256"] != run["public_sha256"]:
        raise ValueError("reference annotations do not bind to these public inputs")
    missing, stale, kinds = [], [], set()
    for p in filled_paths(path, public):
        if stage == "car" and p.name != "formalize_car.json":
            continue
        key = str(p.relative_to(path))
        if not p.exists() or not arc._phase_filled(p):
            missing.append(key)
            continue
        receipt = run["receipts"].get(key)
        if not receipt or receipt["reply_sha256"] != sha(p) or receipt["prompt_sha256"] != sha(p.with_suffix(".prompt.txt")) or run["prompt_hashes"].get(str(p.with_suffix(".prompt.txt").relative_to(path))) != sha(p.with_suffix(".prompt.txt")):
            stale.append(key)
        else:
            kinds.add(receipt["kind"])
    policies, modules, items = [], {}, []
    for policy in public["policies"]:
        pid = policy["id"]
        try:
            p = path / "car" / pid
            arc._verify_prompt_hash(p, "formalize_car", read(p / "manifest.json"))
            if run["sealed_car"].get(pid) != sha(p / "formalize_car.json"):
                raise ValueError("CAR must be advanced and remain unchanged")
            result, module = compare_car(policy, reference["policies"][pid], read(p / "formalize_car.json"))
            modules[pid] = module
            policies.append({"policy": pid, **result})
        except (ValueError, KeyError, FileNotFoundError, arc.BenchConfigError) as error:
            policies.append({"policy": pid, "passed": False, "error": str(error)})
    for item in public["items"] if stage == "all" else []:
        try:
            module = modules[item["policy_id"]]
            expected = reference["items"][item["id"]]
            bundle = path / "items" / item["id"]
            # A copied policy cannot change independently of the sealed CAR.
            if sha(bundle / "formalize_car.json") != run["sealed_car"][item["policy_id"]]:
                raise ValueError("dependent bundle has a different CAR")
            sc = check_phase(bundle, "scenario", expected, module)
            q = check_phase(bundle, "question", expected, module)
            items.append({"item": item["id"], "scenario_passed": sc, "question_passed": q, "passed": sc and q})
        except (ValueError, KeyError, FileNotFoundError, arc.BenchConfigError) as error:
            items.append({"item": item["id"], "passed": False, "error": str(error)})
    complete = not missing and not stale
    status = "PENDING" if not complete else ("MODEL_OUTPUTS_MEASURED" if kinds == {"model"} else "FIXTURE_CONTROL_ONLY")
    report = {"measurement_status": status, "stage": stage, "contract": run["contract"], "public_sha256": run["public_sha256"],
              "implementation": run["implementation"],
              "reference_sha256": sha(reference_path), "missing_fills": missing, "missing_or_stale_receipts": stale,
              "policy_passes": sum(r["passed"] for r in policies), "policy_total": len(policies),
              "item_passes": sum(r["passed"] for r in items), "item_total": len(items),
              "policies": policies, "items": items,
              "acceptance_passed": complete and all(r["passed"] for r in policies + items),
              "model_acceptance_passed": status == "MODEL_OUTPUTS_MEASURED" and all(r["passed"] for r in policies + items),
              "unrecorded_model_fills": sum(r["kind"] == "model" and r["model_id"] == "not recorded" for r in run["receipts"].values()),
              "note": "Development annotation agreement only, including annotated unsupported text and correctly unmatched questions; not answerability, an English-source certificate, held-out accuracy, or ordinary answer release."}
    write(path / ("acceptance.json" if stage == "all" else "car_acceptance.json"), report)
    return report


def compare(before_path, after_path):
    before, after = read(before_path), read(after_path)
    if any(before[k] != after[k] for k in ["public_sha256", "reference_sha256", "implementation", "stage"]):
        raise ValueError("paired runs must use identical public inputs and annotations")
    measured = all(r["measurement_status"] == "MODEL_OUTPUTS_MEASURED" for r in [before, after])
    improved, regressed = [], []
    for field, key in [("policies", "policy"), ("items", "item")]:
        old = {r[key]: r["passed"] for r in before[field]}
        new = {r[key]: r["passed"] for r in after[field]}
        if old.keys() != new.keys():
            raise ValueError("paired cohorts differ")
        improved += [f"{field}/{k}" for k in old if not old[k] and new[k]]
        regressed += [f"{field}/{k}" for k in old if old[k] and not new[k]]
    decision = ("MEASUREMENT_PENDING" if not measured else "REGRESSION" if regressed else
                "MEASURED_DEVELOPMENT_GAIN" if improved and after["model_acceptance_passed"] else
                "NO_MEASURED_GAIN")
    return {"decision": decision, "stage": after["stage"], "improvements": improved, "regressions": regressed,
            "ready_for_dependent_fills": measured and after["model_acceptance_passed"] and not regressed,
            "ready_for_full_regeneration": after["stage"] == "all" and decision == "MEASURED_DEVELOPMENT_GAIN",
            "note": "Development annotations only; this does not establish a 285-item accuracy gain."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("emit")
    p.add_argument("--public", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--contract", choices=["current", "previous"], default="current")
    p = commands.add_parser("compare")
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--after", type=Path, required=True)
    for command in ["advance", "record", "score"]:
        p = commands.add_parser(command)
        p.add_argument("--run", type=Path, required=True)
        if command == "record":
            p.add_argument("--kind", choices=["model", "authored_fixture"], required=True)
            p.add_argument("--model-id")
        if command == "score":
            p.add_argument("--reference", type=Path, required=True)
            p.add_argument("--stage", choices=["car", "all"], default="all")
    args = parser.parse_args()
    try:
        if args.command == "emit":
            result = emit(args.public, args.output, args.contract)
        elif args.command == "advance":
            result = advance(args.run)
        elif args.command == "record":
            result = record(args.run, args.kind, args.model_id)
        elif args.command == "compare":
            result = compare(args.before, args.after)
        else:
            result = score(args.run, args.reference, args.stage)
        print(json.dumps(result, indent=2))
        if args.command == "score" and not result["model_acceptance_passed"]:
            raise SystemExit(2)
        if args.command == "advance" and any(r["status"] != "advanced" for r in result):
            raise SystemExit(2)
        if args.command == "compare" and not result["ready_for_full_regeneration"]:
            raise SystemExit(2)
    except (ValueError, KeyError, FileNotFoundError) as error:
        parser.exit(2, str(error) + "\n")


if __name__ == "__main__":
    main()
