"""Source-audited observation scope and frozen source-repair feedback.

This additive profile retains V4.2's validator and V1 observation contract.
Supplementary entailed checks may remain unobserved but cannot be contradicted.
They must be outside every frozen rule/world/target and required-uncertainty
dependency. This is a fallible source audit, not automatic removal of failures.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import sys
import tempfile
from pathlib import Path

from pydantic import Field

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from bench import commitment_repair_v41 as native  # noqa: E402
from bench import source_observation_contract as observations  # noqa: E402

v1, digest, canonical = native.v1, native.digest, native.canonical
PROFILE = "source-observation-repair-profile-v1"
POLICY = "source-observation-profile-release-v1"


class ScopeReview(v1.Record):
    check_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)


def source_identity():
    return dict(native=native.source_identity(), profile_sha256=_sha(Path(__file__)))


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read(path):
    return v1._decode(Path(path).read_bytes())


def seal_profile(public, target, parent, source_contract, original, scope_reviews):
    source = native._source_request(public, target)
    rule = native.contracts.verify_contract(public, target, parent, source, source_contract)
    draft = observations.verify_contract(public, target, parent, source, original)
    reviews = [ScopeReview.model_validate(x).model_dump(mode="json") for x in scope_reviews]
    ids = [r["check_id"] for r in reviews]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate supplementary check review")
    roots = v1.refs(rule.candidate_query.model_dump(mode="json"))
    for part in rule.target_parts:
        roots |= v1.refs(part.positive_expression.model_dump(mode="json"))
    for condition in rule.necessary_conditions:
        roots |= v1.refs(condition.applicability.model_dump(mode="json"))
        roots |= v1.refs(condition.condition.model_dump(mode="json"))
    for world in rule.world_tests:
        roots |= v1.refs(world.world.model_dump(mode="json"))
    for issue in rule.source_issues:
        if isinstance(issue.restriction, native.contracts.EnumeratedAlternativesRestriction):
            for alternative in issue.restriction.alternatives:
                roots |= v1.refs(alternative.assumption.model_dump(mode="json"))
    predicates = {p.predicate_id: p for p in draft.predicates}
    for unknown in draft.required_uncertainties:
        roots |= {predicates[pid].symbol_id for pid in unknown.predicate_ids}
    checks = {c.check_id: c for c in draft.observation_checks}
    for check_id in ids:
        if check_id not in checks:
            raise ValueError("unknown supplementary check")
        check = checks[check_id]
        if check.expectation != "entailed":
            raise ValueError("uncertainty controls must remain release-critical")
        used = v1.refs(check.expression.model_dump(mode="json"))
        if not used or used & roots:
            raise ValueError("source-dependent observation must remain release-critical")
        if any(predicates[pid].role != "fact" for pid in check.predicate_ids):
            raise ValueError("supplementary checks must use primitive facts")
    reduced = draft.model_dump(mode="json")
    reduced["observation_checks"] = [
        c for c in reduced["observation_checks"] if c["check_id"] not in ids
    ]
    release = observations.seal_contract(public, target, parent, source, reduced)
    body = dict(
        format=PROFILE,
        source_contract_sha256=source_contract["sha256"],
        original_observation_contract=original,
        release_observation_contract=release,
        scope_reviews=reviews,
        source_dependency_symbols=sorted(roots),
        unconnected_release_checks=sorted(
            check.check_id
            for check in draft.observation_checks
            if check.check_id not in ids
            and not v1.refs(check.expression.model_dump(mode="json")) & roots
        ),
        qualification="Explicit fallible source-scope audit; no candidate-selected dropping of checks.",
    )
    return {**body, "sha256": digest(body)}


def verify_profile(public, target, parent, source_contract, profile):
    expected = seal_profile(
        public,
        target,
        parent,
        source_contract,
        profile["original_observation_contract"],
        profile["scope_reviews"],
    )
    if expected != profile:
        raise ValueError("observation profile binding changed")


def qualify(
    public,
    target,
    parent,
    source_contract,
    profile,
    candidate,
    facts,
    uncertainties,
    *,
    timeout_ms=2000,
):
    verify_profile(public, target, parent, source_contract, profile)
    source = native._source_request(public, target)
    required = observations.qualify(
        public,
        target,
        parent,
        source,
        profile["release_observation_contract"],
        candidate,
        facts,
        uncertainties,
        timeout_ms=timeout_ms,
    )
    normalized = observations.normalize_observations(facts)
    native.base.resolve_quotes(public, normalized)
    logic = v1.Logic(observations._probe_formula(v1._formula(candidate)), timeout_ms)
    terms = [logic.term(item["assertion"]) for item in normalized]
    checks = []
    original = observations.DraftObservationContract.model_validate(
        profile["original_observation_contract"]["contract"]
    )
    check_map = {c.check_id: c for c in original.observation_checks}
    blocking = list(required["blocking_reasons"])
    if logic.check(*terms, rules=False)["status"] != "sat":
        blocking.append("supplementary:observation_context_not_nonempty")
    for review in profile["scope_reviews"]:
        check = check_map[review["check_id"]]
        term = logic.term(check.expression.model_dump(mode="json"))
        positive = logic.check(*terms, term, rules=False)["status"]
        negative = logic.check(*terms, v1.z3.Not(term), rules=False)["status"]
        state = (
            "established"
            if (positive, negative) == ("sat", "unsat")
            else "unobserved"
            if (positive, negative) == ("sat", "sat")
            else "contradicted"
            if (positive, negative) == ("unsat", "sat")
            else "unresolved"
        )
        passed = state in {"established", "unobserved"}
        checks.append(
            dict(
                check_id="supplementary:" + check.check_id + ":consistent",
                expected="sat",
                observed=positive,
                opposite_observed=negative,
                passed=passed,
                state=state,
                predicate_ids=list(check.predicate_ids),
                source_quote_ids=list(check.source_quote_ids),
            )
        )
        if not passed:
            blocking.append(checks[-1]["check_id"])
    body = dict(
        format=PROFILE,
        profile_sha256=profile["sha256"],
        required_qualification=required,
        supplementary_checks=checks,
        status="blocked" if blocking else "qualified",
        blocking_reasons=blocking,
        semantic_truth_verified=False,
    )
    return {**body, "sha256": digest(body)}


def feedback(payload, profile, timeout_ms):
    public, target, parent = payload["public"], payload["sealed_target"], payload["parent"]
    initial = payload["authoring_view"]["initial"]
    source = native._source_qualify(
        public, target, parent, payload["source_condition_contract"], parent, timeout_ms
    )
    observed = qualify(
        public,
        target,
        parent,
        payload["source_condition_contract"],
        profile,
        parent,
        initial["observations"],
        initial.get("uncertainties", []),
        timeout_ms=timeout_ms,
    )
    index = []
    rule = payload["source_condition_contract"]["contract"]
    for name, prefix, key in [
        ("necessary_conditions", "condition:", "condition_id"),
        ("world_tests", "world:", "world_id"),
    ]:
        for item in rule[name]:
            index.append((prefix + item[key] + ":", item))
    obs = profile["original_observation_contract"]["contract"]
    for name, prefix in [
        ("observation_checks", "observation:"),
        ("required_uncertainties", "uncertainty:"),
    ]:
        for item in obs[name]:
            index.append((prefix + item["check_id"] + ":", item))
    agenda = []
    for owner, checks in [
        ("source_condition", source["solver_checks"]),
        ("source_observation", observed["required_qualification"]["checks"]),
        ("supplementary", observed["supplementary_checks"]),
    ]:
        for check in checks:
            if check["passed"]:
                continue
            match = next(
                (item for prefix, item in index if check["check_id"].startswith(prefix)), {}
            )
            agenda.append(
                dict(
                    owner=owner,
                    check_id=check["check_id"],
                    expected=check["expected"],
                    observed=check["observed"],
                    predicate_ids=check.get("predicate_ids", match.get("predicate_ids", [])),
                    source_quote_ids=check.get(
                        "source_quote_ids", match.get("source_quote_ids", [])
                    ),
                )
            )
    represented = {item["check_id"] for item in agenda}
    for owner, qualification in [("source_condition", source), ("source_observation", observed)]:
        for reason in qualification["blocking_reasons"]:
            if reason not in represented:
                agenda.append(
                    dict(
                        owner=owner,
                        check_id=reason,
                        expected="qualified",
                        observed="blocking",
                        predicate_ids=[],
                        source_quote_ids=[],
                    )
                )
    return dict(source_condition=source, source_observation=observed, source_repair_agenda=agenda)


PROFILE_PROMPT = """
source_repair_feedback records the actual parent source-rule and observation failures.
Use its source_repair_agenda with the frozen contracts and owned citation catalog.
Policy rule edits do not establish facts in the observation ledger. Repair missing
release-critical observations using supported observation_operations, or suspend.
Use a retaining edit only when applicable source checks already pass. Supplementary
unobserved facts need not be invented; contradictory observations still block.
This feedback is validator output, not an evaluator answer or a reference label.
"""


def prepare(
    public_path,
    parent_path,
    target_path,
    source_contract_path,
    profile_path,
    out,
    *,
    initial_job,
    requested_model,
    development=False,
    timeout_ms=2000,
):
    out = v1._safe(Path(out))
    if out.exists():
        raise ValueError("prepare needs a new directory")
    public, parent, target = map(_read, (public_path, parent_path, target_path))
    contract, profile = map(_read, (source_contract_path, profile_path))
    verify_profile(public, target, parent, contract, profile)
    with tempfile.TemporaryDirectory(prefix="policyproof-observation-profile-") as temp:
        temp = Path(temp).resolve()
        obs_path = temp / "release-observation-contract.json"
        v1._write(obs_path, canonical(profile["release_observation_contract"]))
        native.prepare(
            public_path,
            parent_path,
            target_path,
            source_contract_path,
            obs_path,
            temp / "job",
            initial_job=initial_job,
            requested_model=requested_model,
            development=development,
            timeout_ms=timeout_ms,
        )
        request, reg = _read(temp / "job/request.json"), _read(temp / "job/registration.json")
    request.pop("request_sha256")
    request["prompt"] += PROFILE_PROMPT
    request["payload"]["observation_profile"] = profile
    request["payload"]["source_repair_feedback"] = feedback(request["payload"], profile, timeout_ms)
    for item in request["payload"]["source_repair_feedback"]["source_repair_agenda"]:
        if any(
            item["check_id"].startswith("observation:" + check_id + ":")
            for check_id in profile["unconnected_release_checks"]
        ):
            raise ValueError("unconnected release check needs an explicit source-scope review")
    request["payload"]["authoring_profile"] = source_identity()
    request["request_sha256"] = digest(request)
    raw = canonical(request)
    reg["request_bytes_sha256"] = hashlib.sha256(raw).hexdigest()
    reg["authoring_profile"] = dict(format=PROFILE, source_identity=source_identity())
    out.mkdir(parents=True)
    for directory in (out, out / "native"):
        directory.mkdir(exist_ok=True)
        v1._write(directory / "request.json", raw)
        v1._write(directory / "registration.json", canonical(reg))
    return dict(job=str(out), request_sha256=request["request_sha256"], profile=PROFILE)


def _qualify_result(payload, result, materialized, timeout_ms):
    facts = native._observation_ledger(result, result.get("mathematical_certificate"))
    unknowns = native._uncertainty_ledger(
        payload["authoring_view"], materialized, result.get("mathematical_certificate")
    )
    return qualify(
        payload["public"],
        payload["sealed_target"],
        payload["parent"],
        payload["source_condition_contract"],
        payload["observation_profile"],
        result["candidate"],
        facts,
        unknowns,
        timeout_ms=timeout_ms,
    )


def verify_certificate(public, candidate, target, certificate, *, revoked=()):
    if certificate["sha256"] in set(revoked):
        raise ValueError("observation profile certificate is revoked")
    body = certificate["body"]
    if (
        certificate["sha256"] != digest(body)
        or body["format"] != POLICY
        or body["source_identity"] != source_identity()
    ):
        raise ValueError("observation profile certificate binding changed")
    inner = body["native_certificate"]
    replay = native.verify_certificate(public, candidate, target, inner)
    p = body["observation_profile"]
    inner_body = inner["body"]
    if p["release_observation_contract"] != inner_body["source_observation_contract"]:
        raise ValueError("profile release contract differs from native certificate")
    engine = inner_body["mathematical_certificate"]["body"]["engine_certificate"]["body"]
    observed = qualify(
        public,
        target,
        inner_body["contract_parent"],
        inner_body["source_condition_contract"],
        p,
        candidate,
        engine.get("observations", []),
        engine.get("recipe", {}).get("uncertainties", []),
        timeout_ms=engine["timeout_ms"],
    )
    if observed != body["observation_qualification"] or observed["status"] != "qualified":
        raise ValueError("observation profile qualification replay failed")
    return replay


def collect(out):
    out = v1._safe(Path(out))
    with (out / "collect.lock").open("x"):
        try:
            return _collect(out)
        finally:
            (out / "collect.lock").unlink()


def _collect(out):
    out = v1._safe(Path(out))
    request, reg = _read(out / "request.json"), _read(out / "registration.json")
    if reg.get("authoring_profile") != dict(format=PROFILE, source_identity=source_identity()):
        raise ValueError("registered authoring profile changed")
    if _sha(out / "request.json") != reg["request_bytes_sha256"]:
        raise ValueError("registered request changed")
    payload = request["payload"]
    if payload["authoring_profile"] != source_identity():
        raise ValueError("request authoring profile changed")
    if payload["source_repair_feedback"] != feedback(
        payload, payload["observation_profile"], reg["timeout_ms"]
    ):
        raise ValueError("source repair feedback differs from replay")
    for name in ("request.json", "registration.json"):
        if (out / name).read_bytes() != (out / "native" / name).read_bytes():
            raise ValueError("native request/registration differs from actual dispatch")
    raw = (out / "response.json").read_bytes()
    binding = dict(
        request_sha256=request["request_sha256"],
        raw_response_sha256=hashlib.sha256(raw).hexdigest(),
        registration_sha256=_sha(out / "registration.json"),
    )
    if (out / "result.json").exists():
        prior = _read(out / "result.json")
        if _read(out / "done.json") != {**binding, "result_sha256": digest(prior)}:
            raise ValueError("completed profile result binding changed")
    elif (out / "collection-start.json").exists():
        raise ValueError("interrupted collection; preserve first capture for inspection")
    v1._write(out / "captured-response.json", raw)
    v1._write(out / "collection-start.json", canonical(binding))
    v1._write(out / "native/response.json", raw)
    result = copy.deepcopy(native.collect(out / "native"))
    inner = result.pop("certificate", None)
    result["native_certificate"] = inner
    if result.get("candidate") is not None:
        body, _, _, _ = native.historical.old._decode_authored(raw)
        materialized = native._materialize_typed_reply(
            payload["public"], payload["parent"], payload["authoring_view"], body
        )
        observed = _qualify_result(payload, result, materialized, reg["timeout_ms"])
        result["profile_observation_qualification"] = observed
        result["observation_profile_qualified"] = observed["status"] == "qualified"
        if inner and observed["status"] == "qualified":
            body = dict(
                format=POLICY,
                source_identity=source_identity(),
                native_certificate=inner,
                observation_profile=payload["observation_profile"],
                observation_qualification=observed,
            )
            certificate = dict(body=body, sha256=digest(body))
            verify_certificate(
                payload["public"], result["candidate"], payload["sealed_target"], certificate
            )
            result["certificate"] = certificate
            result["release_qualification"] = POLICY
        elif observed["status"] != "qualified":
            result.update(
                answer="abstain",
                applied=False,
                newly_validated=False,
                disposition="OBSERVATION_PROFILE_BLOCKED",
                scenario_observation_qualified=False,
                source_fidelity_qualified=False,
                errors=[*result.get("errors", []), *observed["blocking_reasons"]],
            )
            result.pop("release_qualification", None)
    result["authoring_profile"] = PROFILE
    result["protocol"] = PROFILE
    result["native_artifact_hashes"] = result.pop("artifact_hashes")
    result["artifact_hashes"] = {
        "captured-response.json": _sha(out / "captured-response.json"),
        "collection-start.json": _sha(out / "collection-start.json"),
        "native/result.json": _sha(out / "native/result.json"),
    }
    if result.get("certificate"):
        v1._write(out / "certificate.json", canonical(result["certificate"]))
        result["artifact_hashes"]["certificate.json"] = _sha(out / "certificate.json")
    v1._write(out / "result.json", canonical(result))
    v1._write(out / "done.json", canonical({**binding, "result_sha256": digest(result)}))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    for name in ("public", "parent", "target", "source-contract", "profile", "out", "initial-job"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--requested-model", required=True)
    p.add_argument("--development", action="store_true")
    p = sub.add_parser("collect")
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "collect":
        result = collect(args.out)
    else:
        result = prepare(
            args.public,
            args.parent,
            args.target,
            args.source_contract,
            args.profile,
            args.out,
            initial_job=args.initial_job,
            requested_model=args.requested_model,
            development=args.development,
        )
    print(canonical(result).decode())


if __name__ == "__main__":
    main()
