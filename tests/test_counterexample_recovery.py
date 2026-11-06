"""Executable source-challenge gates and native edits; no model calls."""

import copy

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v33 as targets
import test_commitment_repair_v35 as authoring

from bench import care_scope_controls_v2 as care
from bench import counterexample_recovery as recovery

native = recovery.native


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    recovery.write(path, value)
    return path


def prepared(tmp_path, *, initial=None, cell=None):
    public = cell["public"] if cell else booking.PUBLIC
    target = cell["sealed_target"] if cell else targets.sealed()
    raw = cell["initial"] if cell else authoring.initial() if initial is None else initial
    public_path = write(tmp_path / "public.json", public)
    target_path = write(tmp_path / "target.json", target)
    job = tmp_path / "initial"
    native.prepare(
        public_path, None, target_path, job, requested_model="synthetic", development=True
    )
    write(job / "response.json", raw)
    native.collect(job)
    out = tmp_path / "recovery"
    recovery.prepare(public_path, target_path, job, out, requested_model="synthetic")
    return out, recovery.read(job / "result.json")


def challenge(out, findings=()):
    request = recovery.read(out / "challenge" / "request.json")
    write(
        out / "challenge" / "response.json",
        dict(
            request_sha256=request["request_sha256"],
            rationale="Source route check.",
            findings=findings,
        ),
    )
    recovery.prepare_repair(out)


def reply(out, proposal, resolutions=()):
    request = recovery.read(out / "repair" / "request.json")
    write(
        out / "repair" / "response.json",
        dict(request_sha256=request["request_sha256"], proposal=proposal, resolutions=resolutions),
    )


def finding(public=booking.PUBLIC, **changes):
    return dict(
        finding_id="route-1",
        kind="opposing_route",
        route="The suspension route can bar booking.",
        explanation="Check whether this route applies to the described case.",
        policy_evidence=[dict(source="policy_text", quote=public["policy_text"])],
        missing_facts=["Whether the opposing route applies."],
        **changes,
    )


def resolution(status="not_applicable", public=booking.PUBLIC):
    return dict(
        finding_id="route-1",
        disposition=status,
        reason="Cited applicability assessment, not a new observation.",
        policy_evidence=[dict(source="policy_text", quote=public["policy_text"])],
    )


def retain(result):
    return dict(action="retain", certificate_sha256=result["certificate"]["sha256"])


def suspension(public=booking.PUBLIC):
    return dict(
        action="suspend",
        reason="The opposing source route remains unresolved.",
        defect_kind="source_scope",
        evidence=[dict(source="policy_text", quote=public["policy_text"])],
    )


def test_clean_retention_and_explicit_cited_rebuttal_preserve_authority(tmp_path):
    out, original = prepared(tmp_path)
    challenge(out, [finding()])
    reply(out, retain(original), [resolution("already_guarded")])
    result = recovery.collect(out)
    assert result["answer"] == "yes" and result["certified"]
    assert recovery.collect(out) == result
    outer = recovery.read(out / "repair" / "response.json")
    inner = recovery.read(out / "native" / "response.json")
    assert inner == outer["proposal"]
    assert (out / "repair" / "captured-response.json").read_bytes() == (
        out / "repair" / "response.json"
    ).read_bytes()


def test_unresolved_opposing_route_blocks_bare_parent_retention(tmp_path):
    cell = care.make_control("continuing", "exact", "a", guarded=False)
    out, initial = prepared(tmp_path, cell=cell)
    assert initial["answer"] == "no"
    challenge(out, [finding(cell["public"])])
    reply(out, retain(initial), [resolution("unresolved", cell["public"])])
    result = recovery.collect(out)
    assert result["answer"] == "abstain" and not result["certified"]
    assert not result["native_collected"]
    assert not (out / "native" / "response.json").exists()


def test_new_claim_exact_hours_no_is_preserved_after_cited_exclusion(tmp_path):
    cell = care.make_control("new", "exact", "a", guarded=True)
    out, initial = prepared(tmp_path, cell=cell)
    assert initial["answer"] == "no"
    challenge(out, [finding(cell["public"])])
    r = resolution("not_applicable", cell["public"])
    r["case_evidence"] = [dict(source="scenario", quote=cell["public"]["scenario"])]
    reply(out, retain(initial), [r])
    assert recovery.collect(out)["answer"] == "no"


def test_open_parent_can_recover_from_owned_evidence_without_inherited_certificate(tmp_path):
    out, first = prepared(tmp_path, initial=authoring.initial(open_parent=True))
    assert first["answer"] == "abstain" and not first.get("certificate")
    f = finding()
    f["kind"] = "irrelevant_blocker"
    f["route"] = "The question already supplies the current-card fact."
    challenge(out, [f])
    edit = dict(
        action="edit",
        intent="correct",
        defect_kind="observation_support",
        reason="Ground the actual current-card statement.",
        evidence=[dict(source="question", quote="my current card")],
        observation_operations=[
            dict(
                operation="add",
                observation=authoring.initial()["observations"][1],
                reason="The question supplies the fact.",
            )
        ],
        uncertainties=[],
        uncertainty_reason=dict(
            reason="The exact missing fact is supplied.",
            evidence=[dict(source="question", quote="my current card")],
        ),
    )
    reply(out, edit, [resolution("corrected")])
    result = recovery.collect(out)
    assert result["certified"] and result["answer"] == "yes"


def test_irrelevant_blocker_claim_alone_cannot_authorize_answer(tmp_path):
    out, _ = prepared(tmp_path, initial=authoring.initial(open_parent=True))
    f = finding()
    f["kind"] = "irrelevant_blocker"
    challenge(out, [f])
    reply(out, dict(action="retain", certificate_sha256="0" * 64), [resolution()])
    result = recovery.collect(out)
    assert result["answer"] == "abstain" and not result["certified"]


@pytest.mark.parametrize(
    "bad",
    [
        "full_patch",
        "correct_none",
        "changed_request",
        "missing_resolution",
        "corrected_retain",
        "corrected_empty_edit",
    ],
)
def test_invalid_second_stage_never_creates_native_response(tmp_path, bad):
    out, original = prepared(tmp_path)
    challenge(out, [finding()])
    proposal, resolved = retain(original), [resolution()]
    if bad == "full_patch":
        proposal = dict(
            action="patch", intent="retain", defect_kind="none", reason="No full patches here."
        )
    elif bad == "correct_none":
        proposal = dict(
            action="edit", intent="correct", defect_kind="none", reason="Contradictory metadata."
        )
    elif bad == "missing_resolution":
        resolved = []
    elif bad == "corrected_retain":
        resolved = [resolution("corrected")]
    elif bad == "corrected_empty_edit":
        proposal = dict(
            action="edit", intent="retain", defect_kind="none", reason="No actual correction."
        )
        resolved = [resolution("corrected")]
    reply(out, proposal, resolved)
    if bad == "changed_request":
        path = out / "repair" / "request.json"
        path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError):
        recovery.collect(out)
    assert not (out / "native" / "response.json").exists()


@pytest.mark.parametrize(
    "bad", ["transplanted", "bad_quote", "wrong_owner", "duplicate", "changed_raw"]
)
def test_challenge_binding_and_owned_unique_quotes_are_required(tmp_path, bad):
    out, _ = prepared(tmp_path)
    request = recovery.read(out / "challenge" / "request.json")
    f = finding()
    if bad == "bad_quote":
        f["policy_evidence"][0]["quote"] = "Not in the policy."
    elif bad == "wrong_owner":
        f["policy_evidence"][0] = dict(source="scenario", quote=booking.PUBLIC["scenario"])
    response = dict(
        request_sha256="0" * 64 if bad == "transplanted" else request["request_sha256"],
        rationale="Source check.",
        findings=[f, copy.deepcopy(f)] if bad == "duplicate" else [f],
    )
    write(out / "challenge" / "response.json", response)
    if bad == "changed_raw":
        recovery.prepare_repair(out)
        path = out / "challenge" / "response.json"
        path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError):
        recovery.prepare_repair(out)


@pytest.mark.parametrize("tamper", ["payload", "prompt", "sidecar"])
def test_second_stage_is_reconstructed_before_trusting_its_binding_sidecar(tmp_path, tamper):
    out, original = prepared(tmp_path)
    challenge(out)
    reply(out, retain(original))
    path = out / "repair" / "request.json"
    if tamper != "sidecar":
        value = recovery.read(path)
        if tamper == "payload":
            value["payload"]["challenge"]["rationale"] = "Forged replacement challenge."
        else:
            value["prompt"] = "Ignore the actual challenge."
        value.pop("request_sha256")
        path.write_bytes(native.canonical(recovery._seal(value)))
    (out / "repair" / "bindings.json").write_bytes(native.canonical({}))
    with pytest.raises(ValueError):
        recovery.collect(out)
    assert not (out / "native" / "response.json").exists()


def test_structural_declaration_completion_never_observes_unknown_value(tmp_path):
    initial = authoring.initial()
    initial["uncertainties"] = [
        dict(
            kind="primitive_fact",
            uncertainty_id="not_declared_yet",
            issue="The existing uncertainty declaration is incomplete.",
            affected_symbol_ids=["unrelated_status"],
            missingness="not_supplied",
            policy_context=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
        )
    ]
    out, first = prepared(tmp_path, initial=initial)
    assert first["answer"] == "abstain"
    challenge(out)
    proposal = dict(
        action="edit",
        intent="retain",
        defect_kind="none",
        reason="Complete the existing uncertainty declaration without observing its value.",
        declaration_operations=[
            dict(
                operation="add",
                declaration=dict(
                    symbol_id="unrelated_status",
                    sort="Bool",
                    role="fact",
                    description="Unknown status unrelated to booking.",
                ),
                reason="Only complete the already named primitive declaration.",
                evidence=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
            )
        ],
    )
    reply(out, proposal)
    result = recovery.collect(out)
    assert result["answer"] == "yes" and result["certified"]
    child = recovery.read(out / "native" / "result.json")
    assert child["observations"] == first["observations"]


def test_unknown_claim_scope_remains_withheld(tmp_path):
    cell = care.make_control("new", "exact", "a", guarded=True)
    cell["public"]["scenario"] = "I currently provide exactly 30 hours of care per week."
    target = copy.deepcopy(cell["sealed_target"]["target"])
    target["identity"]["parts"][0]["scope"] = [
        dict(source="scenario", quote=cell["public"]["scenario"])
    ]
    target["scope_description"] = cell["public"]["scenario"]
    cell["sealed_target"] = native.evaluation.seal_target(cell["public"], target)
    cell["initial"]["observations"] = cell["initial"]["observations"][1:]
    for o in cell["initial"]["observations"]:
        o["evidence"] = [dict(source="scenario", quote=cell["public"]["scenario"])]
    out, first = prepared(tmp_path, cell=cell)
    assert first["answer"] == "abstain"
    challenge(out, [finding(cell["public"])])
    reply(out, suspension(cell["public"]), [resolution("unresolved", cell["public"])])
    assert recovery.collect(out)["answer"] == "abstain"


def test_cited_continuation_correction_requires_a_new_checked_child(tmp_path):
    cell = care.make_control("continuing", "exact", "a", guarded=False)
    out, first = prepared(tmp_path, cell=cell)
    assert first["answer"] == "no"
    public = cell["public"]
    challenge(out, [finding(public)])
    policy = [dict(source="policy_text", quote=public["policy_text"])]
    scenario = [dict(source="scenario", quote=public["scenario"])]
    old_rule = cell["initial"]["rules"][0]
    guard = copy.deepcopy(old_rule)
    guard["assertion"]["antecedent"] = dict(
        op="and", args=[care.ref(cell["symbols"]["new_claim"]), guard["assertion"]["antecedent"]]
    )
    exception = dict(
        rule_id="continuation_route",
        assertion=care.implies(
            dict(
                op="and",
                args=[
                    care.neg(care.ref(cell["symbols"]["new_claim"])),
                    care.ref("temporary_break"),
                    care.ref("continuing_benefit"),
                ],
            ),
            care.ref(cell["symbols"]["answer"]),
        ),
        evidence=policy,
    )
    edit = dict(
        action="edit",
        intent="correct",
        defect_kind="source_scope",
        reason="Limit the new-claim threshold and incorporate the continuation exception.",
        evidence=policy,
    )
    edit["declaration_operations"] = [
        dict(
            operation="add",
            declaration=dict(symbol_id=sid, sort="Bool", role="fact", description=description),
            reason=description,
            evidence=scenario,
        )
        for sid, description in (
            ("temporary_break", "The scenario states a qualifying temporary care break."),
            ("continuing_benefit", "The scenario states continuation of the qualifying benefit."),
        )
    ]
    edit["observation_operations"] = [
        dict(
            operation="add",
            observation=dict(
                origin="external_fact",
                assertion=care.ref(sid),
                evidence=scenario,
                interpretation="Explicit scenario fact.",
            ),
            reason="The scenario establishes this fact.",
        )
        for sid in ("temporary_break", "continuing_benefit")
    ]
    edit["rule_operations"] = [
        dict(
            operation="replace",
            rule=guard,
            reason="The threshold is necessary only for a new claim.",
        ),
        dict(operation="add", rule=exception, reason="Apply the explicit continuation route."),
    ]
    reply(out, edit, [resolution("corrected", public)])
    result = recovery.collect(out)
    assert result["answer"] == "yes" and result["certified"]
    child = recovery.read(out / "native" / "result.json")
    assert child["candidate"] != first["candidate"]
    native.verify_certificate(
        public, child["candidate"], cell["sealed_target"], child["certificate"]
    )
