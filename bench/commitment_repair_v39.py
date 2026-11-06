#!/usr/bin/env python3
"""Bound authoring over the versioned full-sort numeric-uncertainty validator.

Initial and repair prompts match v3.8. Only the explicitly versioned semantic
policy for domainless, referenced numeric primitives changes.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend"), str(ROOT / "bench")]

from pydantic import Field, TypeAdapter  # noqa: E402

from bench import commitment_repair_v38 as historical  # noqa: E402
from bench import commitment_repair_v39_semantics as core  # noqa: E402

v1, base, old, v31 = core.v1, core.base, core.old, core.v31
evaluation = core.evaluation
canonical, digest = core.canonical, core.digest
PROTOCOL = "bound-authoring-commitment-repair-v3.9"
POLICY = "bound-authoring-release-v4"
Initial, Patch = core.Initial, core.Patch


class RuleWrite(v1.Record):
    operation: Literal["add", "replace"]
    rule: v31.Rule
    reason: str = Field(min_length=1)


class RuleRemove(v1.Record):
    operation: Literal["remove"]
    rule_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence: tuple[v31.PolicyQuote, ...] = Field(min_length=1)


class ObservationAdd(v1.Record):
    operation: Literal["add"]
    observation: core.Fact
    reason: str = Field(min_length=1)


class ObservationReplace(v1.Record):
    operation: Literal["replace"]
    entry_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    observation: core.Fact
    reason: str = Field(min_length=1)
    evidence: tuple[v31.ObservationQuote, ...] = Field(min_length=1)


class ObservationRemove(v1.Record):
    operation: Literal["remove"]
    entry_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(min_length=1)
    evidence: tuple[v31.ObservationQuote, ...] = Field(min_length=1)


class QueryEdit(core.QueryBinding):
    reason: str = Field(min_length=1)
    evidence: tuple[v31.QuestionQuote, ...] = Field(min_length=1)


class Explanation(v1.Record):
    reason: str = Field(min_length=1)
    evidence: tuple[base.Quote, ...] = Field(min_length=1)


class Edit(v1.Record):
    action: Literal["edit"]
    intent: Literal["retain", "correct", "withdraw"]
    defect_kind: Literal[
        "none", "query_meaning", "source_semantics", "source_scope", "observation_support"
    ]
    reason: str = Field(min_length=1)
    evidence: tuple[base.Quote, ...] = ()
    declaration_operations: tuple[core.Operation, ...] = ()
    rule_operations: tuple[
        Annotated[RuleWrite | RuleRemove, Field(discriminator="operation")], ...
    ] = ()
    observation_operations: tuple[
        Annotated[
            ObservationAdd | ObservationReplace | ObservationRemove,
            Field(discriminator="operation"),
        ],
        ...,
    ] = ()
    query_operations: tuple[QueryEdit, ...] = ()
    reported_claims: tuple[core.ReportedClaim, ...] | None = None
    uncertainties: tuple[core.Uncertainty, ...] | None = None
    uncertainty_reason: Explanation | None = None
    outputs: tuple[str, ...] | None = None
    interpretation: str | None = Field(default=None, min_length=1)


REPLY = TypeAdapter(
    Annotated[Edit | Patch | core.Retain | core.Suspend, Field(discriminator="action")]
)


def source_identity():
    identity = core.source_identity()
    identity["files"].update(historical.source_identity()["files"])
    identity["files"]["bench/commitment_repair_v39.py"] = hashlib.sha256(
        Path(__file__).read_bytes()
    ).hexdigest()
    return identity


def _copy(value):
    return v1._decode(canonical(value))


def _wrap_certificate(certificate):
    body = dict(format=POLICY, source_identity=source_identity(), engine_certificate=certificate)
    return dict(body=body, sha256=digest(body))


def verify_certificate(public, parent, sealed_target, certificate, *, revoked=()):
    body = certificate["body"]
    if certificate["sha256"] in revoked:
        raise ValueError("parent release certificate is suspended")
    if (
        certificate["sha256"] != digest(body)
        or body["format"] != POLICY
        or body["source_identity"] != source_identity()
    ):
        raise ValueError("release certificate source/binding changed")
    return core.verify_certificate(public, parent, sealed_target, body["engine_certificate"])


def _result(result, *, revoked=()):
    result = _copy(result)
    result["protocol"] = PROTOCOL
    if result.get("certificate"):
        result["certificate"] = _wrap_certificate(result["certificate"])
        certificate_sha = result["certificate"]["sha256"]
        if certificate_sha in revoked or certificate_sha == result.get(
            "revoked_certificate_sha256"
        ):
            # A flattened no-op correction can reproduce the initial recipe.
            # Its certificate remains revoked even if the formula still decides.
            result.pop("certificate")
            result["revoked_certificate_sha256"] = (
                result.get("revoked_certificate_sha256") or certificate_sha
            )
            result["withheld_certificate_sha256"] = certificate_sha
            result.update(
                answer="abstain",
                answer_origin="withheld",
                applied=False,
                newly_validated=False,
                disposition="SUSPENDED_REVOKED_RELEASE",
                validation_stage="revoked_release",
                errors=[*result.get("errors", []), "successor certificate is explicitly revoked"],
            )
    return result


def assess_initial(public_raw, raw, *, sealed_target, timeout_ms=2000):
    return _result(
        core.assess_initial(public_raw, raw, sealed_target=sealed_target, timeout_ms=timeout_ms)
    )


def _entry_id(public, parent, target, observation):
    return digest(
        dict(
            public=digest(public),
            parent=digest(parent),
            target=target["sha256"],
            observation=observation,
        )
    )


def _summary(result):
    return {
        k: result.get(k)
        for k in (
            "answer",
            "applied",
            "disposition",
            "validation_stage",
            "errors",
            "candidate",
            "observations",
            "reported_claims",
        )
    }


def _agenda_witnesses(result):
    diagnostic = result.get("after", result.get("before", {}))
    if all(diagnostic.get(side, {}).get("status") == "sat" for side in ("yes", "no")):
        return {side: _copy(diagnostic[side]["model"]) for side in ("yes", "no")}
    return None


def _verify_agenda(parent, view, replay):
    """Check stable agenda fields and the saved witnesses, not new model choices.

    Opposite-polarity witnesses are advice about the encoded formula, never
    observed case facts. Their exact assignments need not match a fresh solver's
    arbitrary choices, but every saved assignment must independently satisfy the
    unchanged parent and its claimed query polarity.
    """
    stored = view["repair_agenda"]
    current = core.repair_agenda(replay)
    hint = "witness_differing_input_ids"
    if {k: v for k, v in stored.items() if k != hint} != {
        k: v for k, v in current.items() if k != hint
    }:
        raise ValueError("authoring view stable repair agenda changed")
    witnesses = view["agenda_witnesses"]
    if witnesses is None:
        if stored[hint] or _agenda_witnesses(replay) is not None:
            raise ValueError("authoring agenda lacks its opposite-polarity witnesses")
        return
    if not isinstance(witnesses, dict) or set(witnesses) != {"yes", "no"}:
        raise ValueError("authoring agenda needs exactly two opposite-polarity witnesses")
    logic = v1.Logic(parent, view["timeout_ms"])
    normalized = {}
    for side in ("yes", "no"):
        model = witnesses[side]
        if not isinstance(model, dict) or set(model) != set(logic.symbols):
            raise ValueError("authoring agenda witness symbols changed")
        fixed, normalized[side] = [], {}
        for sid, symbol in logic.symbols.items():
            value, sort = model[sid], logic.sorts[sid]
            if sort == "Bool":
                if type(value) is not bool:
                    raise ValueError("authoring agenda witness Boolean value is invalid")
            elif sort in {"Int", "Enum"}:
                if type(value) is not int:
                    raise ValueError("authoring agenda witness integer value is invalid")
            elif sort == "Real":
                if type(value) not in {str, int}:
                    raise ValueError("authoring agenda witness rational value is invalid")
                try:
                    rational = Fraction(value)
                except (ValueError, ZeroDivisionError) as error:
                    raise ValueError(
                        "authoring agenda witness rational value is invalid"
                    ) from error
                value = v1.z3.Q(rational.numerator, rational.denominator)
                normalized[side][sid] = rational
            if sort != "Real":
                normalized[side][sid] = value
            fixed.append(symbol == value)
        checked = logic.check(
            *fixed,
            logic.observed,
            logic.query if side == "yes" else v1.z3.Not(logic.query),
            witness=True,
        )
        if (
            checked["status"] != "sat"
            or checked.get("observation_value") is not True
            or checked.get("query_value") is not (side == "yes")
            or checked.get("independent_rules_witness_check") is not True
        ):
            raise ValueError("authoring agenda witness does not satisfy the parent and polarity")
    differing = [
        sid
        for sid in stored["unobserved_live_input_ids"]
        if normalized["yes"][sid] != normalized["no"][sid]
    ]
    if stored[hint] != differing:
        raise ValueError("authoring agenda witness difference hint changed")


def verify_authoring_view(public, parent, target, view):
    if not isinstance(view, dict):
        raise ValueError("authoring view must be a bound object")
    body = {k: v for k, v in view.items() if k != "sha256"}
    if (
        view["sha256"] != digest(body)
        or view["source_identity"] != source_identity()
        or view["public_sha256"] != digest(public)
        or view["candidate_sha256"] != digest(parent)
        or view["target_sha256"] != target["sha256"]
    ):
        raise ValueError("authoring view source/public/target/parent binding changed")
    initial = Initial.model_validate(view["initial"]).model_dump(mode="json")
    replay = assess_initial(public, initial, sealed_target=target, timeout_ms=view["timeout_ms"])
    if replay.get("candidate") != parent or _summary(replay) != view["assessment"]:
        raise ValueError("authoring view initial replay differs")
    expected = [
        dict(entry_id=_entry_id(public, parent, target, o), observation=o)
        for o in view["initial"]["observations"]
    ]
    if view["observations"] != expected:
        raise ValueError("authoring view observation inventory changed")
    _verify_agenda(parent, view, replay)
    return initial


def _load_initial(directory, public, parent, target):
    """Read and replay a completed initial collection without modifying it."""
    directory = v1._safe(Path(directory))
    names = ("request.json", "registration.json", "response.json", "result.json", "done.json")
    raw = {n: v1._file(directory, n).read_bytes() for n in names}
    request, reg, result, done = [v1._decode(raw[n]) for n in names if n != "response.json"]
    if (
        reg["protocol"] != PROTOCOL
        or reg["source_identity"] != source_identity()
        or type(reg["attempt_budget"]) is not int
        or reg["attempt_budget"] != 1
        or reg["development"] is not True
    ):
        raise ValueError("initial bundle belongs to another source/runtime")
    if (
        request["kind"] != "initial"
        or request["protocol"] != PROTOCOL
        or request["request_sha256"]
        != digest({k: v for k, v in request.items() if k != "request_sha256"})
        or reg["request_bytes_sha256"] != hashlib.sha256(raw["request.json"]).hexdigest()
        or request["payload"]["public"] != public
        or request["payload"]["sealed_target"] != target
        or request["payload"]["parent"] is not None
        or request["payload"]["certificate"] is not None
        or request["payload"].get("revoked")
        or any(
            key in request["payload"]
            for key in ("authoring_view", "repair_agenda", "diagnostics", "symbol_roles")
        )
    ):
        raise ValueError("initial request context/binding changed")
    binding = dict(
        request_sha256=request["request_sha256"],
        raw_response_sha256=hashlib.sha256(raw["response.json"]).hexdigest(),
        registration_sha256=hashlib.sha256(raw["registration.json"]).hexdigest(),
    )
    if any(result.get(k) != v for k, v in binding.items()) or done != dict(
        binding, result_sha256=digest(result)
    ):
        raise ValueError("initial result/done binding changed")
    if (
        result.get("public_sha256") != digest(public)
        or result.get("target_sha256") != target["sha256"]
    ):
        raise ValueError("initial result context changed")
    artifacts = result["artifact_hashes"]
    required = {
        "captured-response.json",
        "collection-start.json",
        "adapted-response.json",
        "parsed-response.json",
    }
    if not required <= set(artifacts):
        raise ValueError("initial collection lacks required artifacts")
    for name, expected in artifacts.items():
        if Path(name).name != name or name in {".", ".."}:
            raise ValueError("unsafe initial artifact name")
        data = v1._file(directory, name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("initial intermediate artifact changed")
        raw[name] = data
    if (
        raw["captured-response.json"] != raw["response.json"]
        or v1._decode(raw["collection-start.json"]) != binding
    ):
        raise ValueError("initial first response binding changed")
    authored, adapted, parsed, _ = old._decode_authored(raw["response.json"])
    if adapted != raw["adapted-response.json"] or parsed != raw["parsed-response.json"]:
        raise ValueError("initial decoded artifacts changed")
    Initial.model_validate(authored)
    initial = _copy(authored)
    replay = assess_initial(public, initial, sealed_target=target, timeout_ms=reg["timeout_ms"])
    if (
        result.get("errors")
        or result.get("candidate") != parent
        or _summary(replay) != _summary(result)
    ):
        raise ValueError("initial assessment is invalid or replay differs")
    if result.get("certificate") != replay.get("certificate"):
        raise ValueError("initial release certificate differs")
    view = dict(
        source_identity=source_identity(),
        public_sha256=digest(public),
        target_sha256=target["sha256"],
        candidate_sha256=digest(parent),
        initial=initial,
        timeout_ms=reg["timeout_ms"],
        assessment=_summary(result),
        observations=[
            dict(entry_id=_entry_id(public, parent, target, o), observation=o)
            for o in initial["observations"]
        ],
        repair_agenda=core.repair_agenda(replay),
        agenda_witnesses=_agenda_witnesses(replay),
        initial_bundle_hashes={n: hashlib.sha256(b).hexdigest() for n, b in raw.items()},
        qualification="Prior authored content, fully revalidated on every edit; not English truth or answer release authority.",
    )
    view["sha256"] = digest(view)
    return view


def _reason(item):
    return dict(reason=item.reason, evidence=[q.model_dump(mode="json") for q in item.evidence])


def materialize_edit(public, parent, target, view, raw, *, timeout_ms=2000):
    """Apply explicit operations once; derive receipts from the actual delta."""
    initial = verify_authoring_view(public, parent, target, view)
    edit = Edit.model_validate(raw)
    base.resolve_quotes(public, edit.model_dump(mode="json"))
    rules = {r["rule_id"]: r for r in initial["rules"]}
    rule_reasons, fact_reasons = {}, {}
    seen = set()
    for op in edit.rule_operations:
        key = op.rule_id if isinstance(op, RuleRemove) else op.rule.rule_id
        if key in seen or (key in rules) == (op.operation == "add"):
            raise ValueError("duplicate, missing or existing rule operation")
        seen.add(key)
        if isinstance(op, RuleRemove):
            del rules[key]
            rule_reasons[key] = _reason(op)
        else:
            rules[key] = op.rule.model_dump(mode="json")
            rule_reasons[key] = dict(reason=op.reason, evidence=rules[key]["evidence"])
    facts = {o["entry_id"]: o["observation"] for o in view["observations"]}
    seen = set()
    for op in edit.observation_operations:
        if isinstance(op, ObservationAdd):
            observation = op.observation.model_dump(mode="json")
            key = _entry_id(public, parent, target, observation)
            if key in facts or key in seen:
                raise ValueError("cannot add an existing observation")
            facts[key] = observation
        else:
            key = op.entry_id
            if (
                key not in facts
                or key in seen
                or key not in {o["entry_id"] for o in view["observations"]}
            ):
                raise ValueError("unknown, foreign or duplicate observation edit")
            original = facts.pop(key)
            for atom in v1.atoms(original["assertion"]):
                fact_reasons[atom] = _reason(op)
            if isinstance(op, ObservationReplace):
                facts[key] = op.observation.model_dump(mode="json")
        seen.add(key)
    queries = {q["part_id"]: q for q in initial["queries"]}
    query_reasons = []
    for op in edit.query_operations:
        if op.part_id not in queries or op.part_id in {q["part_id"] for q in query_reasons}:
            raise ValueError("unknown or duplicate query edit")
        queries[op.part_id] = dict(
            part_id=op.part_id, affirmative_query=op.affirmative_query.model_dump(mode="json")
        )
        query_reasons.append(dict(part_id=op.part_id, **_reason(op)))
    uncertainties = (
        initial["uncertainties"]
        if edit.uncertainties is None
        else [u.model_dump(mode="json") for u in edit.uncertainties]
    )
    if uncertainties != initial["uncertainties"]:
        if edit.uncertainty_reason is None:
            raise ValueError("changing uncertainty requires an explicit cited explanation")
        sources = {q.source for q in edit.uncertainty_reason.evidence}
        for u in initial["uncertainties"]:
            if u not in uncertainties:
                owner = (
                    "question"
                    if u["kind"] == "target_meaning"
                    else "policy_text"
                    if u["kind"] != "primitive_fact"
                    else None
                )
                if (owner and owner not in sources) or (
                    owner is None and not sources & {"question", "scenario"}
                ):
                    raise ValueError("uncertainty change needs evidence owned by its source")
    elif edit.uncertainty_reason is not None:
        raise ValueError("uncertainty explanation supplied without an uncertainty change")
    patch = dict(
        action="patch",
        intent=edit.intent,
        defect_kind=edit.defect_kind,
        reason=edit.reason,
        evidence=[q.model_dump(mode="json") for q in edit.evidence],
        declaration_operations=[o.model_dump(mode="json") for o in edit.declaration_operations],
        rules=list(rules.values()),
        observations=list(facts.values()),
        queries=list(queries.values()),
        reported_claims=initial["reported_claims"]
        if edit.reported_claims is None
        else [c.model_dump(mode="json") for c in edit.reported_claims],
        uncertainties=uncertainties,
        outputs=initial["outputs"] if edit.outputs is None else list(edit.outputs),
        interpretation=initial["interpretation"]
        if edit.interpretation is None
        else edit.interpretation,
        reasons=[],
        withdrawals=[],
    )
    declarations = {d["symbol_id"]: d for d in parent["declarations"]}
    operation_reasons = []
    seen = set()
    for op in edit.declaration_operations:
        sid = op.symbol_id if isinstance(op, core.Remove) else op.declaration.symbol_id
        if sid in seen or (sid in declarations) == (op.operation == "add"):
            raise ValueError("duplicate, missing or existing declaration operation")
        seen.add(sid)
        if isinstance(op, core.Remove):
            del declarations[sid]
        else:
            declarations[sid] = op.declaration.model_dump(mode="json")
        operation_reasons.append(_reason(op))
    typed = Patch.model_validate(patch)
    ledger = core._ledger(typed, parent, None)
    child = old._executable_formula(
        public,
        dict(
            declarations=list(declarations.values()),
            rules=patch["rules"],
            premise=dict(op="and", args=[o["assertion"] for o in ledger]),
            query=core._query(evaluation.verify_target(public, target), typed.queries),
            outputs=patch["outputs"],
            interpretation=patch["interpretation"],
            premise_evidence=[],
            question_evidence=core._legacy_target(evaluation.verify_target(public, target))[
                "question_evidence"
            ],
            uncertainties=[],
        ),
    )
    required, _, _ = v1._deltas(parent, child, timeout_ms)
    changed = {
        d["symbol_id"] for d in parent["declarations"] if d != declarations.get(d["symbol_id"])
    }
    required |= old._affected_rule_acknowledgements(parent, changed)
    _, legacy_to_scoped = old._fact_bindings(parent)
    for kind, key in sorted(required):
        if kind == "symbol":
            continue  # core generates the declaration operation's own receipt
        if kind == "fact":
            if key not in fact_reasons:
                raise ValueError("lost fact needs an explicit observation removal/replacement")
            patch["withdrawals"].append(
                dict(prior_fact_id=legacy_to_scoped[key], **fact_reasons[key])
            )
        else:
            candidates = (
                [rule_reasons[key]]
                if kind == "rule" and key in rule_reasons
                else query_reasons
                if kind == "query"
                else []
            )
            candidates = [*candidates, *operation_reasons]
            owner = "policy_text" if kind == "rule" else "question"
            reasons = [r for r in candidates if any(q["source"] == owner for q in r["evidence"])]
            if not reasons:
                raise ValueError("changed component lacks its author's owned semantic explanation")
            patch["reasons"].append(
                dict(
                    component=kind,
                    component_id=key,
                    reason="; ".join(r["reason"] for r in reasons),
                    evidence=[q for r in reasons for q in r["evidence"] if q["source"] == owner],
                )
            )
    return patch


def _check_uncertainty_revision(initial, patch):
    """A snapshot's blockers cannot disappear through a retain/default field."""
    current = {u.uncertainty_id: u for u in patch.uncertainties}
    for previous in Initial.model_validate(initial).uncertainties:
        if current.get(previous.uncertainty_id) == previous:
            continue
        if patch.intent not in {"correct", "withdraw"} or not patch.evidence:
            raise ValueError("clearing/revising uncertainty needs an explicit cited correction")
        allowed = {
            "source_rule": {"source_semantics", "source_scope"},
            "source_scope": {"source_scope", "source_semantics"},
            "target_meaning": {"query_meaning"},
            "primitive_fact": {"observation_support", "source_semantics", "source_scope"},
        }[previous.kind]
        if patch.defect_kind not in allowed:
            raise ValueError("uncertainty correction must name the matching semantic defect")
        owners = (
            {"question"}
            if previous.kind == "target_meaning"
            else {"policy_text"}
            if previous.kind != "primitive_fact"
            else {"question", "scenario"}
            if patch.defect_kind == "observation_support"
            else {"policy_text"}
        )
        if not owners & {q.source for q in patch.evidence}:
            raise ValueError("uncertainty correction lacks evidence owned by its source")


def assess(
    public_raw,
    parent_raw,
    raw,
    *,
    sealed_target,
    authoring_view,
    certificate=None,
    revoked=(),
    timeout_ms=2000,
):
    public = v1.RepairInput.model_validate(public_raw).model_dump(mode="json")
    parent = v1._formula(parent_raw)
    engine = None
    original = _copy(raw)
    try:
        if certificate:
            verify_certificate(public, parent, sealed_target, certificate, revoked=revoked)
            engine = certificate["body"]["engine_certificate"]
        initial = verify_authoring_view(public, parent, sealed_target, authoring_view)
        reply = REPLY.validate_python(raw)
        if isinstance(reply, Edit):
            raw = materialize_edit(
                public, parent, sealed_target, authoring_view, raw, timeout_ms=timeout_ms
            )
        elif isinstance(reply, core.Retain):
            if certificate is None or reply.certificate_sha256 != certificate["sha256"]:
                raise ValueError("retain requires the exact v3.9 release certificate")
            raw = dict(action="retain", certificate_sha256=engine["sha256"])
        if raw.get("action") == "patch":
            _check_uncertainty_revision(initial, Patch.model_validate(raw))
        result = core.assess(
            public,
            parent,
            raw,
            sealed_target=sealed_target,
            certificate=engine,
            timeout_ms=timeout_ms,
        )
    except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
        result = dict(
            answer="abstain",
            applied=False,
            newly_validated=False,
            parent=parent,
            parent_preserved=True,
            disposition="AUTHORING_REJECTED",
            validation_stage="authoring_binding",
            errors=[str(error)],
        )
        try:
            objection = core._semantic_objection(public, original)
        except (KeyError, TypeError, ValueError):
            objection = False  # absent/invalid quotations do not substantiate an objection
        if engine and not objection:
            core._preserve_release(result, engine)
        elif engine:
            result["revoked_certificate_sha256"] = certificate["sha256"]
    if result.get("revoked_certificate_sha256") and certificate:
        result["revoked_certificate_sha256"] = certificate["sha256"]
    return _result(result, revoked=revoked)


def quote_options(public):
    """Schema-shaped, unique contextual quotes; repeated lines gain exact context."""
    options = []
    for source in ("question", "scenario", "policy_text"):
        text = public[source]
        offset = 0
        for line in text.splitlines(keepends=True):
            if line.strip():
                start, end = offset, offset + len(line.rstrip("\r\n"))
                while (
                    text.find(text[start:end]) != start
                    or text.find(text[start:end], start + 1) >= 0
                ) and (start > 0 or end < len(text)):
                    start, end = max(0, start - 80), min(len(text), end + 80)
                item = dict(source=source, quote=text[start:end])
                if item not in options:
                    options.append(item)
            offset += len(line)
    return options


REPAIR_PROMPT = (
    core.PROMPT
    + """
For repair, authoring_view contains the original complete authored initial and
repair_agenda. These are hypotheses, not established truth. An OPEN snapshot
grants no release, retain, rule-omission or validated-fact authority. Use action
edit to express actual changes once: add/replace/remove rules or observations,
and replace target-part queries. Observation entry IDs name edits only. Omitted
edit categories retain authored content, including uncertainty; changes to
uncertainty need an owned cited explanation. Operator code constructs the full
candidate, computes required receipts, and revalidates everything. Keep explicit
semantic intent and cited defects; the operator never invents them. Alternatively
action patch uses the full strict v3.4 shape. quote_options contains source/quote
records with unique context; copy those two fields only, preserving exact text.
"""
)

INITIAL_PROMPT = """Return one schema-root Initial reply once. Use only the supplied
public policy, scenario, question and frozen target. No evaluator, outside
knowledge, other agents or feedback retries. Author the executable policy program
needed for this target, with explicit uncertainty where the source does not fix a
primitive fact, rule meaning, source scope or target meaning.

Distinguish observed events from policy conclusions. Receiving a fine, denial,
letter or other event alone does not establish its lawfulness or entitlement.
Preserve the actual event and any supplied content as facts; apply a supported
policy rule when that event or content establishes an outcome. A claimant's
quoted belief is not an entitlement fact. Put reported
beliefs and asserted conclusions in reported_claims, never in observations.
Declare observed circumstances and events as primitive fact symbols. Executable
observations may assert only those facts, never derived or decision outputs.
For example, "I received a fine" can support a fine_received fact, but does not
establish a fine_was_lawful decision. Keep unknown facts free and describe their
missingness in typed uncertainties.

Prefer query-relevant observations and rules. Narrative details that do not affect
the target may remain outside the executable premise; do not manufacture rules or
facts merely to connect every scenario detail. "Need not apply" removes an
obligation to apply; it does not mean "may not apply". Do not rely on an unrelated
restriction to make a mistranslated rule harmless.

quote_options already contains complete unique contextual source/quote records.
When citing, copy the selected source and quote exactly and completely; do not
shorten the quote or rebuild its locator. Keep missing numeric domains unresolved
unless the source supplies a complete encoded domain. Return only the Initial
schema object.
"""

# Compatibility name for repair-oriented callers; prepare chooses explicitly.
PROMPT = REPAIR_PROMPT


def prepare(
    public_path,
    parent_path,
    target_path,
    out,
    *,
    initial_job=None,
    certificate_path=None,
    revoked=(),
    timeout_ms=2000,
    requested_model="unassigned",
    development=False,
):
    out = v1._safe(Path(out))
    if out.exists():
        raise ValueError("prepare needs a new job directory")
    if not development:
        raise ValueError("v3.9 is development-only until its local acceptance gate passes")
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise ValueError("invalid timeout")
    public = v1.RepairInput.model_validate(v1._decode(Path(public_path).read_bytes())).model_dump(
        mode="json"
    )
    parent = v1._formula(v1._decode(Path(parent_path).read_bytes())) if parent_path else None
    target = v1._decode(Path(target_path).read_bytes())
    evaluation.verify_target(public, target)
    if (parent is None) != (initial_job is None):
        raise ValueError("repair requires --initial-job; initial generation cannot inherit a job")
    if parent is None and revoked:
        raise ValueError("initial generation cannot inherit revocation state; use a repair job")
    view = _load_initial(initial_job, public, parent, target) if parent else None
    certificate = v1._decode(Path(certificate_path).read_bytes()) if certificate_path else None
    if certificate:
        if parent is None:
            raise ValueError("initial job cannot inherit a certificate")
        verify_certificate(public, parent, target, certificate, revoked=revoked)
    schema = REPLY.json_schema() if parent else Initial.model_json_schema()
    base.check_schema(schema)
    payload = dict(
        public=public,
        parent=parent,
        sealed_target=target,
        certificate=certificate,
        revoked=list(revoked),
        quote_options=quote_options(public),
    )
    if parent:
        payload.update(
            authoring_view=view,
            repair_agenda=view["repair_agenda"],
            diagnostics=base._diagnose(parent, timeout_ms),
            symbol_roles={
                role: [d["symbol_id"] for d in parent["declarations"] if d["role"] == role]
                for role in ("fact", "derived", "decision")
            },
        )
    request = dict(
        protocol=PROTOCOL,
        kind="repair" if parent else "initial",
        prompt=REPAIR_PROMPT if parent else INITIAL_PROMPT,
        schema=schema,
        payload=payload,
    )
    request["request_sha256"] = digest(request)
    registration = dict(
        protocol=PROTOCOL,
        source_identity=source_identity(),
        timeout_ms=timeout_ms,
        attempt_budget=1,
        development=True,
        request_bytes_sha256=hashlib.sha256(canonical(request)).hexdigest(),
        operator_metadata=dict(
            requested_model=requested_model, actual_model="unavailable", settings="unavailable"
        ),
    )
    out.mkdir(parents=True)
    v1._write(out / "request.json", canonical(request))
    v1._write(out / "registration.json", canonical(registration))
    return dict(job=str(out), request_sha256=request["request_sha256"])


def _preserve_release(result, certificate):
    core._preserve_release(result, certificate["body"]["engine_certificate"])
    result["certificate"] = certificate
    return result


def collect(out):
    out = v1._safe(Path(out))
    for name in (*old.ARTIFACTS, "certificate.json"):
        v1._file(out, name)
    with (out / "collect.lock").open("x"):
        try:
            return _collect(out)
        finally:
            (out / "collect.lock").unlink()


def _collect(out):
    reg = v1._decode((out / "registration.json").read_bytes())
    if reg["protocol"] != PROTOCOL or reg["source_identity"] != source_identity():
        raise ValueError("registered source/environment changed")
    request_bytes = (out / "request.json").read_bytes()
    if hashlib.sha256(request_bytes).hexdigest() != reg["request_bytes_sha256"]:
        raise ValueError("registered request changed")
    request = v1._decode(request_bytes)
    if request["request_sha256"] != digest(
        {k: v for k, v in request.items() if k != "request_sha256"}
    ):
        raise ValueError("request self binding changed")
    if request["kind"] == "initial" and request["payload"].get("revoked"):
        raise ValueError("initial generation cannot inherit revocation state; use a repair job")
    raw = (out / "response.json").read_bytes()
    binding = dict(
        request_sha256=request["request_sha256"],
        raw_response_sha256=hashlib.sha256(raw).hexdigest(),
        registration_sha256=hashlib.sha256((out / "registration.json").read_bytes()).hexdigest(),
    )
    if (out / "result.json").exists():
        done = v1._decode((out / "done.json").read_bytes())
        result = v1._decode((out / "result.json").read_bytes())
        if done != {**binding, "result_sha256": digest(result)}:
            raise ValueError("completed result or binding changed")
        if (out / "captured-response.json").read_bytes() != raw:
            raise ValueError("first capture changed")
        for name, expected in result["artifact_hashes"].items():
            if Path(name).name != name or name in {".", ".."}:
                raise ValueError("unsafe native artifact name")
            if hashlib.sha256(v1._file(out, name).read_bytes()).hexdigest() != expected:
                raise ValueError("intermediate artifact changed")
        for name in ("adapted-response.json", "parsed-response.json", "certificate.json"):
            if (out / name).exists() != (name in result["artifact_hashes"]):
                raise ValueError("unexpected intermediate artifact")
        return result
    if (out / "collection-start.json").exists():
        raise ValueError("interrupted collection; preserve first capture for inspection")
    v1._write(out / "captured-response.json", raw)
    v1._write(out / "collection-start.json", canonical(binding))
    artifacts = ["captured-response.json", "collection-start.json"]
    try:
        body, adapted, parsed, transport = old._decode_authored(raw)
    except (TypeError, UnicodeError, ValueError) as error:
        result = dict(
            protocol=PROTOCOL,
            answer="abstain",
            applied=False,
            newly_validated=False,
            disposition="TRANSPORT_REJECTED",
            errors=[str(error)],
        )
        result["transport_receipt"] = dict(
            status="rejected", raw_sha256=binding["raw_response_sha256"], error=str(error)
        )
        payload = request["payload"]
        if payload.get("certificate") and payload.get("parent"):
            try:
                verify_certificate(
                    payload["public"],
                    payload["parent"],
                    payload["sealed_target"],
                    payload["certificate"],
                    revoked=payload["revoked"],
                )
            except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as certificate_error:
                result["errors"].append(str(certificate_error))
            else:
                _preserve_release(result, payload["certificate"])
                result["validation_stage"] = "transport"
    else:
        v1._write(out / "adapted-response.json", adapted)
        v1._write(out / "parsed-response.json", parsed)
        artifacts.extend(["adapted-response.json", "parsed-response.json"])
        payload = request["payload"]
        if request["kind"] == "initial":
            result = assess_initial(
                payload["public"],
                body,
                sealed_target=payload["sealed_target"],
                timeout_ms=reg["timeout_ms"],
            )
        else:
            result = assess(
                payload["public"],
                payload["parent"],
                body,
                sealed_target=payload["sealed_target"],
                authoring_view=payload["authoring_view"],
                certificate=payload["certificate"],
                revoked=payload["revoked"],
                timeout_ms=reg["timeout_ms"],
            )
        result["transport_receipt"] = transport
    if result.get("certificate"):
        v1._write(out / "certificate.json", canonical(result["certificate"]))
        artifacts.append("certificate.json")
    result.update(
        **binding,
        public_sha256=digest(request["payload"]["public"]),
        target_sha256=request["payload"]["sealed_target"]["sha256"],
        operator_metadata=reg["operator_metadata"],
        new_dispatch_retry=False,
        artifact_hashes={
            name: hashlib.sha256((out / name).read_bytes()).hexdigest() for name in artifacts
        },
    )
    v1._write(out / "result.json", canonical(result))
    v1._write(out / "done.json", canonical({**binding, "result_sha256": digest(result)}))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("identity")
    p = sub.add_parser("prepare")
    for name in ("public", "target", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    inputs = p.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--parent", type=Path)
    inputs.add_argument("--initial", action="store_true")
    p.add_argument("--certificate", type=Path)
    p.add_argument("--initial-job", type=Path)
    p.add_argument("--revoked", action="append", default=[])
    p.add_argument("--development", action="store_true")
    p.add_argument("--requested-model", required=True)
    p.add_argument("--timeout-ms", type=int, default=2000)
    p = sub.add_parser("collect")
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "identity":
        print(canonical(source_identity()).decode())
        return
    try:
        result = (
            collect(args.out)
            if args.command == "collect"
            else prepare(
                args.public,
                args.parent,
                args.target,
                args.out,
                initial_job=args.initial_job,
                certificate_path=args.certificate,
                revoked=args.revoked,
                development=args.development,
                requested_model=args.requested_model,
                timeout_ms=args.timeout_ms,
            )
        )
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(2, "error: " + str(error) + "\n")
    print(canonical(result).decode())


if __name__ == "__main__":
    main()
