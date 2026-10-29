import importlib.util
import json
import sys
import zipfile
from pathlib import Path

import pytest
from app.dsl.ast import Expr
from app.translation.claim_policy import (
    ClaimAudit,
    ClaimProgram,
    ClaimProposal,
    RejectedClaim,
    SourceExclusion,
    SupportedClaim,
    audit_request,
    decide_claim,
    policy_request,
    typed_claim,
    validate_claim,
    validate_program,
    validate_response,
)
from app.translation.decision import Citation, Situation, fingerprint
from app.translation.direct_policy import DocumentGap, source_hash
from test_direct_policy import example, observed


def proposal(binding):
    return ClaimProposal(
        claim=SupportedClaim(
            status="supported",
            goal=binding.goal,
            evidence=binding.evidence,
            reason="The asked source role and typed permission",
        )
    )


def rejected(public, kind="non_boolean"):
    return ClaimProposal(
        claim=RejectedClaim(
            status="unsupported",
            kind=kind,
            evidence=(Citation(start=0, end=len(public.question), quote=public.question),),
            reason="Untrusted candidate classification",
            unrepresentable_feature="Candidate needs an independent check",
        )
    )


def program(binding, policy):
    return ClaimProgram(
        claim_sha256=fingerprint(proposal(binding)),
        policy=policy,
        coverage_statement="All clauses governing the frozen claim are included",
    )


def controller():
    path = Path(__file__).resolve().parents[1] / "bench/claim_measurement.py"
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location("claim_controller_tests", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def begin(tmp_path, *, members=1):
    module = controller()
    public, policy, binding = example(mode="conditional")
    inputs, out = tmp_path / "public.json", tmp_path / "run"
    module.write(
        inputs, [{"id": f"sample_{i}", **public.model_dump(mode="json")} for i in range(members)]
    )
    module.prepare(inputs, out, "conditional")
    return module, out, public, policy, binding


def return_role(module, out, tmp_path, role, fill):
    count = len(list(tmp_path.glob("*.zip")))
    exported, returned = tmp_path / f"export-{count}.zip", tmp_path / f"returned-{count}.zip"
    module.export_pack(out, exported, role)
    with (
        zipfile.ZipFile(exported) as original,
        zipfile.ZipFile(returned, "x", zipfile.ZIP_DEFLATED) as filled,
    ):
        for name in original.namelist():
            blob = original.read(name)
            if name.endswith("/response.json"):
                frame = json.loads(original.read(name.replace("/response.json", "/request.json")))
                envelope = json.loads(blob)
                value = fill(frame)
                envelope.update(
                    provider="synthetic",
                    model="fixture",
                    settings="test fixture; no model call",
                    response=value,
                )
                blob = json.dumps(envelope).encode()
            filled.writestr(name, blob)
    result = module.import_pack(out, returned)
    return exported, returned, result


def clear_audit(frame):
    return ClaimAudit(
        claim_sha256=frame["payload"]["claim_sha256"],
        program_sha256=frame["payload"]["program_sha256"],
        findings=(),
        interpretation="Synthetic independent audit of claim and governing source scope",
    ).model_dump(mode="json")


def audit_finding(frame, kind="missing_governing_clause"):
    text = frame["payload"]["policy_text"]
    return {
        **clear_audit(frame),
        "findings": [
            {
                "kind": kind,
                "target_ids": [
                    t["symbol_id"]
                    for t in frame["payload"]["claim"]["claim"]["goal"]["contract"]["targets"]
                ],
                "relevance": "This source condition governs the frozen asked permission",
                "evidence": [
                    {"source": "policy_text", "start": 0, "end": len(text), "quote": text}
                ],
                "rule_ids": [],
                "exclusion_ids": [],
                "correction": "Recheck the governing source condition",
            }
        ],
    }


def enter_audit(module, out, tmp_path, binding, policy):
    return_role(module, out, tmp_path, "claim", lambda _: proposal(binding).model_dump(mode="json"))
    module.advance(out)
    return_role(
        module, out, tmp_path, "policy", lambda _: program(binding, policy).model_dump(mode="json")
    )
    module.advance(out)


def test_positive_complete_path_and_exact_freeze(tmp_path):
    m, out, public, policy, binding = begin(tmp_path)
    enter_audit(m, out, tmp_path, binding, policy)
    assert m.status(out)["pending_phases"] == {"claim_audit": 1}
    return_role(m, out, tmp_path, "review", clear_audit)
    m.advance(out)
    assert m.status(out)["pending_phases"] == {"scenario": 1}
    return_role(
        m,
        out,
        tmp_path,
        "scenario",
        lambda _: observed(public, accredited=True, suspended=False).model_dump(mode="json"),
    )
    assert m.advance(out)["states"] == {"COMMITTED": 1}
    state, _ = m.load(out)
    result = m.read(out / state["items"]["sample_0"]["result"])
    assert result["answer"] == "yes" and result["retained_rules"] == ["entry_rule"]
    m.freeze(out)
    assert m.verify_frozen(out)["items"][0] == result
    before = (out / "state.json").read_bytes()
    m.advance(out)
    assert (out / "state.json").read_bytes() == before


@pytest.mark.parametrize("action", ["enter", "use a workshop", "request a licence"])
def test_claim_module_keeps_exception_and_necessary_direction(action):
    p, policy, binding = example(
        action=action, condition=Expr.ref("accredited"), mode="conditional"
    )
    restriction = policy.rules[0].model_copy(
        update={
            "rule_id": "restriction",
            "relation": "necessary",
            "condition": Expr(op="not", arg=Expr.ref("suspended")),
        }
    )
    policy = policy.model_copy(update={"rules": (*policy.rules, restriction)})
    q, module = proposal(binding), program(binding, policy)
    assert (
        decide_claim(p, q, module, observed(p, accredited=True, suspended=True))["answer"] == "no"
    )
    assert (
        decide_claim(p, q, module, observed(p, accredited=True, suspended=False))["answer"] == "yes"
    )


def test_unrelated_source_passage_excluded_without_global_gap():
    p, policy, binding = example(mode="conditional")
    unrelated = "Harbour operators may allocate berths at their discretion."
    text = p.policy_text + "\n\n" + unrelated
    p = p.model_copy(update={"policy_text": text})
    policy = policy.model_copy(update={"source_sha256": source_hash(text)})
    citation = Citation(start=text.index(unrelated), end=len(text), quote=unrelated)
    exclusion = SourceExclusion(
        exclusion_id="harbour",
        passage=citation,
        basis="actor",
        evidence=(citation,),
        reason="Harbour operators allocating berths are distinct from the applicant entering",
    )
    module = program(binding, policy).model_copy(update={"exclusions": (exclusion,)})
    validate_program(
        text,
        fingerprint(proposal(binding)),
        typed_claim(proposal(binding)),
        module.model_dump(mode="json"),
    )
    result = decide_claim(
        p, proposal(binding), module, observed(p, accredited=True, suspended=False)
    )
    assert result["answer"] == "yes" and len(result["source_exclusions"]) == 1


def test_genuine_unknown_gap_remains_blocking_after_clear_audit(tmp_path):
    m, out, p, policy, binding = begin(tmp_path)
    gap = DocumentGap(
        gap_id="uncertain_scope",
        evidence=policy.rules[0].evidence[0],
        reason="A governing condition is not representable",
    )
    policy = policy.model_copy(update={"gaps": (gap,)})
    enter_audit(m, out, tmp_path, binding, policy)
    return_role(m, out, tmp_path, "review", clear_audit)
    m.advance(out)
    return_role(
        m,
        out,
        tmp_path,
        "scenario",
        lambda _: observed(p, accredited=True, suspended=False).model_dump(mode="json"),
    )
    assert m.advance(out)["states"] == {"ABSTAIN": 1}


def test_exclusion_cannot_remove_submitted_governing_evidence():
    p, policy, binding = example()
    c = policy.rules[0].evidence[0]
    module = program(binding, policy).model_copy(
        update={
            "exclusions": (
                SourceExclusion(
                    exclusion_id="false_exclusion",
                    passage=c,
                    evidence=(c,),
                    basis="narrative",
                    reason="Untrusted exclusion",
                ),
            )
        }
    )
    with pytest.raises(ValueError, match="overlaps"):
        validate_program(
            p.policy_text,
            fingerprint(proposal(binding)),
            typed_claim(proposal(binding)),
            module.model_dump(mode="json"),
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("actor", "different actor"),
        ("action", "different act"),
        ("object", "different object"),
        ("level", "application"),
    ],
)
def test_frozen_identity_cannot_drift(field, value):
    p, policy, binding = example()
    policy = policy.model_copy(
        update={"targets": (policy.targets[0].model_copy(update={field: value}),)}
    )
    with pytest.raises(ValueError):
        validate_program(
            p.policy_text,
            fingerprint(proposal(binding)),
            typed_claim(proposal(binding)),
            program(binding, policy).model_dump(mode="json"),
        )


def test_source_request_never_contains_reference_context_or_bindings():
    p, policy, binding = example()
    marker = "PRIVATE_SCENARIO_MARKER"
    p = p.model_copy(update={"scenario": marker})
    frame = policy_request(p, proposal(binding))
    assert marker not in json.dumps(frame)
    assert set(frame["payload"]) == {
        "policy_text",
        "source_sha256",
        "question",
        "claim_sha256",
        "typed_claim",
    }
    assert set(frame["payload"]["typed_claim"]) == {"symbols", "query", "targets", "answer_mode"}


@pytest.mark.parametrize(
    "kind", ["non_boolean", "ambiguous_reference", "multiple_instances", "unsupported_logic"]
)
def test_rejection_needs_independent_review_and_can_be_confirmed(tmp_path, kind):
    m, out, p, _, _ = begin(tmp_path)
    candidate = rejected(p, kind)
    return_role(m, out, tmp_path, "claim", lambda _: candidate.model_dump(mode="json"))
    status = m.advance(out)
    assert status["states"] == {"PENDING": 1} and status["pending_phases"] == {"claim_review": 1}

    def confirm(frame):
        return {
            "candidate_sha256": frame["payload"]["candidate_sha256"],
            "assessment": "confirmed",
            "proposal": frame["payload"]["candidate"],
            "evidence": [
                {"source": "question", "start": 0, "end": len(p.question), "quote": p.question}
            ],
            "reason": "Independent synthetic rejection check",
        }

    return_role(m, out, tmp_path, "review", confirm)
    assert m.advance(out)["states"] == {"ABSTAIN": 1}


def test_false_rejection_corrected_before_policy_compilation(tmp_path):
    m, out, p, _, binding = begin(tmp_path)
    return_role(m, out, tmp_path, "claim", lambda _: rejected(p).model_dump(mode="json"))
    m.advance(out)

    def correct(frame):
        return {
            "candidate_sha256": frame["payload"]["candidate_sha256"],
            "assessment": "corrected",
            "proposal": proposal(binding).model_dump(mode="json"),
            "evidence": [
                {"source": "question", "start": 0, "end": len(p.question), "quote": p.question}
            ],
            "reason": "This is a representable Boolean permission, not absent vocabulary",
        }

    return_role(m, out, tmp_path, "review", correct)
    assert m.advance(out)["pending_phases"] == {"claim_policy": 1}
    state, _ = m.load(out)
    assert m.current_claim(out, state["items"]["sample_0"]) == proposal(binding)


def test_bad_rejection_schema_cannot_smuggle_goal():
    p, _, binding = example()
    raw = rejected(p).model_dump(mode="json")
    raw["claim"]["goal"] = binding.goal.model_dump(mode="json")
    with pytest.raises(ValueError):
        validate_claim(p, raw, "determinate")


def test_one_semantic_repair_then_audit_stops(tmp_path):
    m, out, _, policy, binding = begin(tmp_path)
    enter_audit(m, out, tmp_path, binding, policy)
    return_role(m, out, tmp_path, "review", audit_finding)
    assert m.advance(out)["pending_phases"] == {"claim_policy_repair": 1}
    revised = program(binding, policy).model_copy(
        update={"coverage_statement": "The revised source scope is explicitly accounted for"}
    )
    return_role(m, out, tmp_path, "policy", lambda _: revised.model_dump(mode="json"))
    m.advance(out)
    return_role(m, out, tmp_path, "review", audit_finding)
    assert m.advance(out)["states"] == {"ABSTAIN": 1}
    assert m.status(out)["semantic_repairs_issued"] == 1


def test_claim_fidelity_finding_stops_without_mutating_frozen_goal(tmp_path):
    m, out, _, policy, binding = begin(tmp_path)
    enter_audit(m, out, tmp_path, binding, policy)
    frozen = (out / "claims/sample_0.json").read_bytes()
    return_role(m, out, tmp_path, "review", lambda f: audit_finding(f, "claim"))
    assert m.advance(out)["states"] == {"ABSTAIN": 1}
    assert (out / "claims/sample_0.json").read_bytes() == frozen
    assert m.status(out)["semantic_repairs_issued"] == 0


def test_stale_or_scenario_based_source_audit_rejected():
    p, policy, binding = example()
    frame = audit_request(p, proposal(binding), program(binding, policy))
    raw = clear_audit(frame)
    raw["program_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="different"):
        validate_response(frame, raw)
    raw = audit_finding(frame)
    raw["findings"][0]["evidence"] = [
        {"source": "scenario", "start": 0, "end": len(p.scenario), "quote": p.scenario}
    ]
    with pytest.raises(ValueError, match="never scenario"):
        validate_response(frame, raw)


def test_claim_structural_allowance_is_finite(tmp_path):
    m, out, _, _, _ = begin(tmp_path)
    return_role(m, out, tmp_path, "claim", lambda _: {"broken": True})
    assert m.advance(out)["pending_phases"] == {"claim_shape": 1}
    return_role(m, out, tmp_path, "claim", lambda _: {"broken": True})
    assert m.advance(out)["states"] == {"ERROR": 1}


def test_policy_structure_is_separate_from_semantic_allowance(tmp_path):
    m, out, _, policy, binding = begin(tmp_path)
    return_role(m, out, tmp_path, "claim", lambda _: proposal(binding).model_dump(mode="json"))
    m.advance(out)
    return_role(m, out, tmp_path, "policy", lambda _: {"broken": True})
    assert m.advance(out)["pending_phases"] == {"claim_policy_shape": 1}
    return_role(
        m, out, tmp_path, "policy", lambda _: program(binding, policy).model_dump(mode="json")
    )
    m.advance(out)
    return_role(m, out, tmp_path, "review", audit_finding)
    assert m.advance(out)["pending_phases"] == {"claim_policy_repair": 1}
    return_role(m, out, tmp_path, "policy", lambda _: {"broken": True})
    assert m.advance(out)["states"] == {"ERROR": 1}


def test_missing_observations_are_not_refilled_and_can_yield_conditional(tmp_path):
    m, out, _, policy, binding = begin(tmp_path)
    enter_audit(m, out, tmp_path, binding, policy)
    return_role(m, out, tmp_path, "review", clear_audit)
    m.advance(out)
    return_role(m, out, tmp_path, "scenario", lambda _: Situation().model_dump(mode="json"))
    assert m.advance(out)["states"] == {"CONDITIONAL": 1}


def test_no_factual_inputs_complete_locally_after_audit(tmp_path):
    m, out, _, policy, binding = begin(tmp_path)
    policy = policy.model_copy(
        update={"rules": (policy.rules[0].model_copy(update={"condition": Expr.boolean(True)}),)}
    )
    enter_audit(m, out, tmp_path, binding, policy)
    return_role(m, out, tmp_path, "review", clear_audit)
    assert m.advance(out)["states"] == {"COMMITTED": 1}
    assert not m.status(out)["pending_phases"]


def test_registered_pack_integrity_and_first_reply_no_overwrite(tmp_path):
    m, out, _, _, binding = begin(tmp_path)
    exported, returned, _ = return_role(
        m, out, tmp_path, "claim", lambda _: proposal(binding).model_dump(mode="json")
    )
    assert m.import_pack(out, returned)["imported"] == 0
    state_before = (out / "state.json").read_bytes()
    for member in [
        "TASK_GUIDE.md",
        "manifest.json",
        next(n for n in zipfile.ZipFile(exported).namelist() if n.endswith("/request.json")),
    ]:
        bad = tmp_path / (str(len(list(tmp_path.glob("*.zip")))) + ".zip")
        with zipfile.ZipFile(returned) as original, zipfile.ZipFile(bad, "x") as z:
            for n in original.namelist():
                z.writestr(n, original.read(n) + (b" " if n == member else b""))
        with pytest.raises(ValueError, match="nonresponse"):
            m.import_pack(out, bad)
        assert (out / "state.json").read_bytes() == state_before
    bad = tmp_path / "overwrite.zip"
    with zipfile.ZipFile(returned) as original, zipfile.ZipFile(bad, "x") as z:
        for n in original.namelist():
            blob = original.read(n)
            if n.endswith("/response.json"):
                envelope = json.loads(blob)
                envelope["model"] = "different"
                blob = json.dumps(envelope).encode()
            z.writestr(n, blob)
    with pytest.raises(ValueError, match="overwrite"):
        m.import_pack(out, bad)


def test_freeze_and_score_refuse_pending_without_reading_annotations(tmp_path):
    m, out, _, _, _ = begin(tmp_path)
    with pytest.raises(ValueError, match="terminal"):
        m.freeze(out)
    import claim_score

    with pytest.raises(FileNotFoundError, match="decision-freeze"):
        claim_score.score(out, tmp_path / "DO_NOT_OPEN_ANNOTATIONS.json")


def test_changed_request_or_public_source_refused(tmp_path):
    m, out, _, _, _ = begin(tmp_path)
    path = next((out / "requests").glob("*.json"))
    original = path.read_bytes()
    v = m.read(path)
    v["prompt"] += "changed"
    m.write(path, v)
    with pytest.raises(ValueError, match="request changed"):
        m.status(out)
    path.write_bytes(original)
    values = m.read(out / "public.json")
    values[0]["scenario"] += "changed"
    m.write(out / "public.json", values)
    with pytest.raises(ValueError, match="public inputs"):
        m.status(out)


def test_old_protocol_checkpoint_cannot_be_loaded(tmp_path):
    m, out, _, _, _ = begin(tmp_path)
    state = m.read(out / "state.json")
    state["protocol"] = "direct-refinement-v2"
    m.write(out / "state.json", state)
    with pytest.raises(ValueError, match="different source code"):
        m.load(out)


def test_evaluator_fields_refused_before_run_created(tmp_path):
    m = controller()
    p, _, _ = example()
    inputs = tmp_path / "bad.json"
    out = tmp_path / "no-run"
    m.write(inputs, [{"id": "sample", **p.model_dump(mode="json"), "answers": ["yes"]}])
    with pytest.raises(ValueError, match="evaluators"):
        m.prepare(inputs, out, "conditional")
    assert not out.exists()


def test_semantic_repair_reuses_identical_audit_and_stops_without_refill(tmp_path):
    m, out, _, policy, binding = begin(tmp_path)
    enter_audit(m, out, tmp_path, binding, policy)
    return_role(m, out, tmp_path, "review", audit_finding)
    m.advance(out)
    return_role(
        m, out, tmp_path, "policy", lambda _: program(binding, policy).model_dump(mode="json")
    )
    status = m.advance(out)
    assert status["states"] == {"ABSTAIN": 1}
    assert status["exact_request_reuses"] == 1
    assert not status["pending_phases"]


def test_review_and_shape_correction_can_recover_a_governing_condition(tmp_path):
    m, out, p, policy, binding = begin(tmp_path)
    loose = policy.model_copy(
        update={"rules": (policy.rules[0].model_copy(update={"condition": Expr.boolean(True)}),)}
    )
    enter_audit(m, out, tmp_path, binding, loose)
    return_role(m, out, tmp_path, "review", audit_finding)
    m.advance(out)
    return_role(
        m, out, tmp_path, "policy", lambda _: program(binding, policy).model_dump(mode="json")
    )
    assert m.advance(out)["pending_phases"] == {"claim_audit": 1}
    return_role(m, out, tmp_path, "review", clear_audit)
    m.advance(out)
    return_role(
        m,
        out,
        tmp_path,
        "scenario",
        lambda _: observed(p, accredited=False, suspended=False).model_dump(mode="json"),
    )
    assert m.advance(out)["states"] == {"ABSTAIN": 1}
    state, _ = m.load(out)
    assert m.read(out / state["items"]["sample_0"]["result"])["answer"] == "abstain"


def test_submitted_disconnected_contradiction_is_never_filtered():
    p, policy, binding = example(mode="conditional")
    extra = policy.symbols[0].model_copy(update={"symbol_id": "unrelated_fact"})
    target = policy.targets[0].model_copy(
        update={
            "symbol_id": "unrelated_fact",
            "actor": extra.actor,
            "object": extra.object,
            "action": "an unrelated status",
            "level": "fact",
        }
    )
    positive = policy.rules[0].model_copy(
        update={
            "rule_id": "contradiction_positive",
            "head": Expr.ref("unrelated_fact"),
            "condition": Expr.boolean(True),
        }
    )
    negative = positive.model_copy(
        update={
            "rule_id": "contradiction_negative",
            "head": Expr(op="not", arg=Expr.ref("unrelated_fact")),
        }
    )
    policy = policy.model_copy(
        update={
            "symbols": (*policy.symbols, extra),
            "targets": (*policy.targets, target),
            "rules": (*policy.rules, positive, negative),
        }
    )
    result = decide_claim(
        p,
        proposal(binding),
        program(binding, policy),
        observed(p, accredited=True, suspended=False),
    )
    assert result["answer"] == "abstain"
    assert set(result["retained_rules"]) == {
        "entry_rule",
        "contradiction_positive",
        "contradiction_negative",
    }


def test_import_preflights_whole_pack_before_recording_any_reply(tmp_path):
    m, out, _, _, binding = begin(tmp_path, members=2)
    exported = tmp_path / "blank.zip"
    bad = tmp_path / "bad-metadata.zip"
    m.export_pack(out, exported, "claim")
    before = (out / "state.json").read_bytes()
    index = 0
    with zipfile.ZipFile(exported) as original, zipfile.ZipFile(bad, "x") as z:
        for n in original.namelist():
            blob = original.read(n)
            if n.endswith("/response.json"):
                envelope = json.loads(blob)
                envelope.update(
                    provider="synthetic",
                    model="fixture" if index == 0 else "",
                    settings="synthetic fixture",
                    response=proposal(binding).model_dump(mode="json"),
                )
                blob = json.dumps(envelope).encode()
                index += 1
            z.writestr(n, blob)
    with pytest.raises(ValueError, match="metadata"):
        m.import_pack(out, bad)
    assert (out / "state.json").read_bytes() == before
    assert not (out / "receipts").exists()


def test_duplicate_json_keys_rejected_without_recording(tmp_path):
    m, out, _, _, binding = begin(tmp_path)
    exported = tmp_path / "blank.zip"
    bad = tmp_path / "duplicate-keys.zip"
    m.export_pack(out, exported, "claim")
    with zipfile.ZipFile(exported) as original, zipfile.ZipFile(bad, "x") as z:
        for n in original.namelist():
            blob = original.read(n)
            if n.endswith("/response.json"):
                envelope = json.loads(blob)
                envelope.update(
                    provider="synthetic",
                    model="fixture",
                    settings="test fixture",
                    response=proposal(binding).model_dump(mode="json"),
                )
                blob = (
                    json.dumps(envelope)
                    .replace(
                        '"provider": "synthetic"',
                        '"provider": "synthetic", "provider": "synthetic"',
                    )
                    .encode()
                )
            z.writestr(n, blob)
    with pytest.raises(ValueError, match="duplicate JSON"):
        m.import_pack(out, bad)
    assert not (out / "receipts").exists()


def test_independent_review_role_cannot_be_mixed_with_policy_authoring(tmp_path):
    m, out, p, _, binding = begin(tmp_path, members=2)
    index = iter([proposal(binding).model_dump(mode="json"), rejected(p).model_dump(mode="json")])
    return_role(m, out, tmp_path, "claim", lambda _: next(index))
    m.advance(out)
    assert m.status(out)["pending_phases"] == {"claim_policy": 1, "claim_review": 1}
    with pytest.raises(ValueError, match="separately"):
        m.export_pack(out, tmp_path / "mixed.zip")
    assert not (tmp_path / "mixed.zip").exists()


def test_public_validator_is_read_only_and_does_not_retry(tmp_path):
    m, out, _, _, binding = begin(tmp_path)
    _, returned, _ = return_role(
        m, out, tmp_path, "claim", lambda _: proposal(binding).model_dump(mode="json")
    )
    import validate_claim_pack

    before = returned.read_bytes()
    report = validate_claim_pack.validate_pack(returned)
    assert report["valid"] == 1 and report["invalid"] == 0
    assert returned.read_bytes() == before


def test_freeze_revalidates_original_first_reply_instead_of_trusting_cache(tmp_path):
    m, out, _, policy, binding = begin(tmp_path)
    policy = policy.model_copy(
        update={"rules": (policy.rules[0].model_copy(update={"condition": Expr.boolean(True)}),)}
    )
    enter_audit(m, out, tmp_path, binding, policy)
    return_role(m, out, tmp_path, "review", clear_audit)
    m.advance(out)
    state, _ = m.load(out)
    task = state["items"]["sample_0"]["program_task"]
    canonical = m.read(out / "validated" / (task + ".json"))
    canonical["coverage_statement"] = "Tampered cached source meaning"
    m.write(out / "validated" / (task + ".json"), canonical)
    validation = m.read(out / "validation" / (task + ".json"))
    validation["canonical_response_sha256"] = fingerprint(canonical)
    m.write(out / "validation" / (task + ".json"), validation)
    with pytest.raises(ValueError, match="original first reply"):
        m.freeze(out)


def test_corrected_rejection_cannot_claim_confirmation():
    p, policy, binding = example()
    candidate = rejected(p)
    from app.translation.claim_policy import review_request

    frame = review_request(p, candidate, "determinate")
    raw = {
        "candidate_sha256": fingerprint(candidate),
        "assessment": "confirmed",
        "proposal": proposal(binding).model_dump(mode="json"),
        "evidence": [
            {"source": "question", "start": 0, "end": len(p.question), "quote": p.question}
        ],
        "reason": "Changed meaning",
    }
    with pytest.raises(ValueError, match="unchanged/corrected"):
        validate_response(frame, raw)
