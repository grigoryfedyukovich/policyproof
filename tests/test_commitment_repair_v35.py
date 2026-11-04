"""Bound authoring continuity and authority boundaries, without model calls."""

import copy
import hashlib
import json

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v33 as prior

from bench import commitment_repair_v35 as repair


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    path.write_text(json.dumps(value))


def initial(*, open_parent=False, source_uncertainty=False):
    patch = prior.proposal()
    raw = {k: patch[k] for k in ("rules", "observations", "queries", "outputs", "interpretation")}
    raw.update(action="initial", declarations=booking.parent()["declarations"])
    raw["reported_claims"] = [
        dict(
            origin="reported_belief",
            interpretation="The speaker reports clear weather; this establishes no permission.",
            evidence=[dict(source="scenario", quote="The sky is clear.")],
        )
    ]
    if open_parent:
        raw["observations"] = raw["observations"][:1]
        raw["uncertainties"] = [
            dict(
                kind="primitive_fact",
                uncertainty_id="card_status",
                issue="The encoded ledger has no current-card observation.",
                affected_symbol_ids=["current"],
                missingness="not_supplied",
                policy_context=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
            )
        ]
    if source_uncertainty:
        raw.setdefault("uncertainties", []).append(
            dict(
                kind="source_scope",
                uncertainty_id="suspension_scope",
                issue="The cited suspension exception needs source review.",
                evidence=[dict(source="policy_text", quote="Suspended members may not book.")],
            )
        )
    return raw


def collected(tmp_path, raw=None):
    public_path, target_path = tmp_path / "public.json", tmp_path / "target.json"
    write(public_path, booking.PUBLIC)
    write(target_path, prior.sealed())
    job = tmp_path / "initial"
    repair.prepare(public_path, None, target_path, job, development=True)
    write(job / "response.json", initial() if raw is None else raw)
    repair.collect(job)
    result = read(job / "result.json")
    parent_path = tmp_path / "parent.json"
    write(parent_path, result.get("candidate", booking.parent()))
    return public_path, parent_path, target_path, job, result


def prepared_repair(tmp_path, raw=None):
    public, parent, target, initial_job, result = collected(tmp_path, raw)
    job = tmp_path / "repair"
    repair.prepare(public, parent, target, job, initial_job=initial_job, development=True)
    request = read(job / "request.json")
    return job, request["payload"], result


def assess(payload, raw, certificate=None, **kwargs):
    return repair.assess(
        payload["public"],
        payload["parent"],
        raw,
        sealed_target=payload["sealed_target"],
        authoring_view=payload["authoring_view"],
        certificate=certificate,
        **kwargs,
    )


def patch_from_view(payload):
    authored = payload["authoring_view"]["initial"]
    return dict(
        action="patch",
        intent="retain",
        defect_kind="none",
        reason="Revalidate complete previously authored content.",
        **{
            key: authored.get(key, [])
            for key in (
                "rules",
                "observations",
                "reported_claims",
                "queries",
                "outputs",
                "interpretation",
                "uncertainties",
            )
        },
    )


def edit(**changes):
    return dict(
        action="edit",
        intent="retain",
        defect_kind="none",
        reason="Revalidate unchanged authored content and its uncertainties.",
        **changes,
    )


def corrected_edit(**changes):
    return dict(
        action="edit",
        intent="correct",
        defect_kind="source_semantics",
        reason="Correct the cited source interpretation.",
        evidence=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
        **changes,
    )


def test_open_authoring_view_preserves_owned_fields_and_actual_blockers(tmp_path):
    authored = initial(open_parent=True, source_uncertainty=True)
    original = copy.deepcopy(authored)
    job, payload, first = prepared_repair(tmp_path, authored)
    view = payload["authoring_view"]
    for key, value in authored.items():
        assert view["initial"][key] == value
    assert first["answer"] == "abstain" and "certificate" not in first
    assert payload.get("certificate") is None
    assert payload["repair_agenda"]["owner"] == "source"
    assert payload["repair_agenda"]["blocking_uncertainties"]
    assert view["observations"][0]["observation"] == authored["observations"][0]
    assert len(view["observations"][0]["entry_id"]) == 64
    for rule in view["initial"]["rules"]:
        assert all(set(citation) == {"source", "quote"} for citation in rule["evidence"])
    assert authored == original
    assert not (job / "certificate.json").exists()


def test_open_snapshot_roundtrip_is_not_release_authority(tmp_path):
    job, payload, first = prepared_repair(tmp_path, initial(open_parent=True))
    write(job / "response.json", patch_from_view(payload))
    repair.collect(job)
    result = read(job / "result.json")
    assert result["answer"] == first["answer"] == "abstain"
    assert result["candidate"] == first["candidate"]
    assert result["disposition"] == "NEEDS_SEMANTIC_REVIEW"
    assert not result.get("certificate")
    retained = assess(payload, dict(action="retain", certificate_sha256="0" * 64))
    assert retained["answer"] == "abstain" and not retained.get("certificate")
    omitted_rules = patch_from_view(payload)
    omitted_rules.pop("rules")
    assert assess(payload, omitted_rules)["answer"] == "abstain"
    referenced = patch_from_view(payload)
    referenced["observations"] = [
        dict(
            origin="validated_parent_fact",
            fact_id=payload["authoring_view"]["observations"][0]["entry_id"],
        )
    ]
    assert assess(payload, referenced)["answer"] == "abstain"


@pytest.mark.parametrize(
    "name",
    [
        "request.json",
        "registration.json",
        "response.json",
        "captured-response.json",
        "result.json",
        "done.json",
        "parsed-response.json",
    ],
)
def test_saved_initial_bundle_changes_are_rejected_before_prepare(tmp_path, name):
    public, parent, target, initial_job, _ = collected(tmp_path)
    artifact = initial_job / name
    if name == "result.json":
        value = read(artifact)
        value["answer"] = "no"
        write(artifact, value)
    elif name == "done.json":
        value = read(artifact)
        value["result_sha256"] = "0" * 64
        write(artifact, value)
    else:
        artifact.write_bytes(artifact.read_bytes() + b" ")
    output = tmp_path / "repair"
    with pytest.raises((ValueError, OSError)):
        repair.prepare(public, parent, target, output, initial_job=initial_job, development=True)
    assert not output.exists()


@pytest.mark.parametrize("changed", ["public", "parent", "target"])
def test_snapshot_cannot_cross_public_parent_or_target_bindings(tmp_path, changed):
    public, parent, target, initial_job, _ = collected(tmp_path)
    if changed == "public":
        write(public, dict(booking.PUBLIC, scenario="A different person is a member."))
    elif changed == "parent":
        altered = read(parent)
        altered["interpretation"] = "Another interpretation of the parent."
        write(parent, altered)
    else:
        capsule = read(target)
        capsule["target"]["meaning"] = "A differently interpreted target."
        write(target, repair.evaluation.seal_target(booking.PUBLIC, capsule["target"]))
    with pytest.raises(ValueError):
        repair.prepare(
            public, parent, target, tmp_path / "repair", initial_job=initial_job, development=True
        )


def test_repair_requires_completed_valid_initial_bundle(tmp_path):
    public, parent, target, initial_job, _ = collected(tmp_path)
    with pytest.raises(ValueError):
        repair.prepare(public, parent, target, tmp_path / "bare", development=True)
    (initial_job / "done.json").unlink()
    with pytest.raises((ValueError, OSError)):
        repair.prepare(
            public, parent, target, tmp_path / "partial", initial_job=initial_job, development=True
        )


def test_open_snapshot_tampering_cannot_change_a_missing_fact_into_an_observation(tmp_path):
    _, payload, _ = prepared_repair(tmp_path, initial(open_parent=True))
    original = copy.deepcopy(payload["authoring_view"])
    payload["authoring_view"]["initial"]["observations"] = initial()["observations"]
    result = assess(payload, patch_from_view(payload))
    assert result["answer"] == "abstain" and not result.get("applied")
    assert original != payload["authoring_view"]


def test_native_offsets_remain_invalid_in_authored_rules(tmp_path):
    _, payload, _ = prepared_repair(tmp_path)
    raw = patch_from_view(payload)
    raw["rules"] = payload["parent"]["rules"]
    result = assess(payload, raw)
    assert result["answer"] == "abstain" and not result.get("applied")


def test_existing_dispatch_ledger_verifies_saved_v35_collections(tmp_path):
    public, parent, target, initial_job, first = collected(tmp_path)
    args = tmp_path / "args.json"
    write(args, dict(model="offline-fixture"))
    ledger = repair.evaluation.DispatchLedger(tmp_path / "dispatch")
    ledger.create(
        [dict(tag="initial", request=initial_job / "request.json", args=args)],
        repair.source_identity(),
        diagnostic=True,
    )
    ledger.reserve("initial", repair.source_identity())
    ledger.finish("initial", initial_job / "response.json")
    assert ledger.verify_collection("initial", first)
    assert ledger.complete()["evaluation_complete"]
    before = hashlib.sha256((initial_job / "response.json").read_bytes()).hexdigest()
    repair.collect(initial_job)
    assert read(initial_job / "result.json") == first
    assert hashlib.sha256((initial_job / "response.json").read_bytes()).hexdigest() == before


@pytest.mark.parametrize("open_parent", [False, True])
def test_edit_materializes_complete_authored_ledger_and_keeps_unchanged_uncertainty(
    tmp_path, open_parent
):
    _, payload, first = prepared_repair(tmp_path, initial(open_parent=open_parent))
    before = copy.deepcopy(payload)
    result = assess(payload, edit())
    assert result["answer"] == first["answer"]
    assert result["candidate"] == first["candidate"]
    assert bool(result.get("certificate")) is not open_parent
    assert payload == before
    if open_parent:
        assert result["uncertainty_receipts"] == first["uncertainty_receipts"]


def test_explicit_rule_edit_gets_derived_receipts_without_duplicate_acknowledgements(tmp_path):
    wrong = initial()
    wrong["rules"][0]["assertion"]["consequent"] = booking.neg(booking.ref("can_book"))
    _, payload, first = prepared_repair(tmp_path, wrong)
    assert first["answer"] == "no"
    raw = corrected_edit(
        rule_operations=[
            dict(
                operation="replace",
                rule=initial()["rules"][0],
                reason="The policy grants permission when both stated conditions hold.",
            )
        ]
    )
    result = assess(payload, raw)
    assert result["applied"] and result["answer"] == "yes", result
    assert repair.v1.expression(
        result["candidate"]["rules"][0]["assertion"]
    ) == repair.v1.expression(initial()["rules"][0]["assertion"])
    assert "reasons" not in raw and "withdrawals" not in raw
    for invalid in (
        dict(raw, intent="retain", defect_kind="none", evidence=[]),
        dict(raw, evidence=[]),
    ):
        rejected = assess(payload, invalid)
        assert not rejected.get("applied") and rejected["answer"] == "abstain", rejected


def test_explicit_observation_removal_generates_exact_withdrawal(tmp_path):
    _, payload, _ = prepared_repair(tmp_path)
    current = next(
        item
        for item in payload["authoring_view"]["observations"]
        if repair.v1.refs(item["observation"]["assertion"]) == {"current"}
    )
    raw = dict(
        action="edit",
        intent="correct",
        defect_kind="observation_support",
        reason="Withdraw the current-card reading for explicit review.",
        evidence=[dict(source="question", quote="my current card")],
        observation_operations=[
            dict(
                operation="remove",
                entry_id=current["entry_id"],
                reason="The card-status interpretation is withdrawn, not defaulted false.",
                evidence=[dict(source="question", quote="my current card")],
            )
        ],
    )
    result = assess(payload, raw)
    assert result["answer"] == "abstain", result
    assert repair.v1.expression(result["candidate"]["premise"]) == repair.v1.expression(
        booking.ref("member")
    )
    assert not result.get("certificate")
    foreign = copy.deepcopy(raw)
    foreign["observation_operations"][0]["entry_id"] = "0" * 64
    rejected = assess(payload, foreign)
    assert rejected["answer"] == "abstain" and not rejected.get("applied")


def test_observation_edit_cannot_put_a_reported_belief_in_executable_premise(tmp_path):
    _, payload, _ = prepared_repair(tmp_path, initial(open_parent=True))
    observation = copy.deepcopy(initial()["observations"][1])
    observation["origin"] = "reported_belief"
    raw = corrected_edit(
        observation_operations=[
            dict(operation="add", observation=observation, reason="Treat a belief as evidence.")
        ],
        uncertainties=[],
    )
    result = assess(payload, raw)
    assert result["answer"] == "abstain" and not result.get("applied")


def test_noop_edit_does_not_drop_source_scope_blocker(tmp_path):
    _, payload, _ = prepared_repair(tmp_path, initial(source_uncertainty=True))
    result = assess(payload, edit())
    assert result["answer"] == "abstain" and not result.get("certificate")
    assert result["disposition"] == "NEEDS_SEMANTIC_REVIEW"


def test_reported_claim_changes_cannot_change_executable_answer(tmp_path):
    _, payload, _ = prepared_repair(tmp_path)
    raw = edit(
        reported_claims=[
            dict(
                origin="policy_conclusion",
                interpretation="The speaker thinks room booking is forbidden.",
                evidence=[dict(source="question", quote=booking.PUBLIC["question"])],
            )
        ]
    )
    result = assess(payload, raw)
    assert result["answer"] == "yes" and result["applied"], result
    assert result["candidate"]["premise"] == payload["parent"]["premise"]


def test_noop_query_edit_does_not_generate_a_surplus_query_acknowledgement(tmp_path):
    _, payload, _ = prepared_repair(tmp_path)
    raw = edit(
        query_operations=[
            dict(
                part_id="booking",
                affirmative_query=booking.ref("can_book"),
                reason="The unchanged literal target still asks booking permission.",
                evidence=[dict(source="question", quote=booking.PUBLIC["question"])],
            )
        ]
    )
    result = assess(payload, raw)
    assert result["applied"] and result["answer"] == "yes", result
    assert ["query", "query"] not in result["receipt_preflight"]["required_changes"]


def test_removing_redundant_ledger_entry_does_not_invent_a_fact_withdrawal(tmp_path):
    authored = initial()
    redundant = copy.deepcopy(authored["observations"][0])
    redundant["assertion"] = booking.both(booking.ref("member"), booking.ref("current"))
    redundant["evidence"].append(dict(source="question", quote="my current card"))
    authored["observations"].append(redundant)
    _, payload, _ = prepared_repair(tmp_path, authored)
    entry = next(
        item
        for item in payload["authoring_view"]["observations"]
        if repair.v1.refs(item["observation"]["assertion"]) == {"member"}
    )
    raw = dict(
        action="edit",
        intent="correct",
        defect_kind="observation_support",
        reason="Remove the duplicate ledger entry while retaining its asserted fact.",
        evidence=[dict(source="scenario", quote="I am a member.")],
        observation_operations=[
            dict(
                operation="remove",
                entry_id=entry["entry_id"],
                reason="Membership remains established by the retained conjunction.",
                evidence=[dict(source="scenario", quote="I am a member.")],
            )
        ],
    )
    result = assess(payload, raw)
    assert result["applied"] and result["answer"] == "yes", result
    assert not any(kind == "fact" for kind, _ in result["receipt_preflight"]["required_changes"])


@pytest.mark.parametrize("include_question_evidence", [True, False])
def test_declaration_edit_needs_owned_explanation_for_every_affected_component(
    tmp_path, include_question_evidence
):
    _, payload, _ = prepared_repair(tmp_path)
    replacement = copy.deepcopy(booking.parent()["declarations"][-1])
    replacement["description"] = "Literal permission to book the room in this question."
    evidence = [dict(source="policy_text", quote=booking.PUBLIC["policy_text"])]
    if include_question_evidence:
        evidence.append(dict(source="question", quote=booking.PUBLIC["question"]))
    raw = corrected_edit(
        declaration_operations=[
            dict(
                operation="replace",
                declaration=replacement,
                reason="Clarify the decision used by both the policy rule and literal query.",
                evidence=evidence,
            )
        ]
    )
    result = assess(payload, raw)
    if include_question_evidence:
        assert result["applied"] and result["answer"] == "yes", result
    else:
        assert not result.get("applied") and result["answer"] == "abstain", result


@pytest.mark.parametrize("shape", ["edit", "patch"])
def test_retain_cannot_silently_clear_an_existing_source_blocker(tmp_path, shape):
    _, payload, _ = prepared_repair(tmp_path, initial(source_uncertainty=True))
    raw = edit(uncertainties=[]) if shape == "edit" else patch_from_view(payload)
    raw["uncertainties"] = []
    if shape == "edit":
        raw["uncertainty_reason"] = dict(
            reason="The source uncertainty was supposedly resolved.",
            evidence=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
        )
    result = assess(payload, raw)
    assert result["answer"] == "abstain" and not result.get("certificate"), result
    assert not result.get("applied")


def test_clearing_uncertainty_needs_correct_intent_and_its_owned_explanation(tmp_path):
    _, payload, _ = prepared_repair(tmp_path, initial(source_uncertainty=True))
    raw = dict(
        action="edit",
        intent="correct",
        defect_kind="source_scope",
        reason="The quoted exception is in scope and the encoded scenario satisfies the route.",
        evidence=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
        uncertainties=[],
        uncertainty_reason=dict(
            reason="Resolve the declared source-scope question from the supplied policy.",
            evidence=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
        ),
    )
    result = assess(payload, raw)
    assert result["applied"] and result["answer"] == "yes", result
    raw["uncertainty_reason"]["evidence"] = [
        dict(source="scenario", quote=booking.PUBLIC["scenario"])
    ]
    rejected = assess(payload, raw)
    assert not rejected.get("applied") and rejected["answer"] == "abstain", rejected


def test_wrapped_release_replays_and_retains_but_objection_revokes_its_public_id(tmp_path):
    _, payload, first = prepared_repair(tmp_path)
    certificate = first["certificate"]
    retained = assess(
        payload,
        dict(action="retain", certificate_sha256=certificate["sha256"]),
        certificate=certificate,
    )
    assert retained["answer"] == "yes" and retained["candidate"] == first["candidate"]
    assert retained["certificate"] == certificate
    malformed = assess(payload, dict(action="edit"), certificate=certificate)
    assert malformed["answer"] == "yes" and malformed["certificate"] == certificate
    objection = dict(
        action="suspend",
        reason="Review the explicitly cited suspension exception.",
        defect_kind="source_scope",
        evidence=[dict(source="policy_text", quote="Suspended members may not book.")],
    )
    suspended = assess(payload, objection, certificate=certificate)
    assert suspended["answer"] == "abstain"
    assert suspended["revoked_certificate_sha256"] == certificate["sha256"]
    revoked = assess(
        payload,
        dict(action="retain", certificate_sha256=certificate["sha256"]),
        certificate=certificate,
        revoked=[certificate["sha256"]],
    )
    assert revoked["answer"] == "abstain" and not revoked.get("certificate")


def test_rehashed_stale_wrapped_certificate_cannot_authorize_fallback(tmp_path):
    _, payload, first = prepared_repair(tmp_path)
    stale = copy.deepcopy(first["certificate"])
    stale["body"]["source_identity"] = {}
    stale["sha256"] = repair.digest(stale["body"])
    result = assess(payload, dict(action="edit"), certificate=stale)
    assert result["answer"] == "abstain" and not result.get("certificate")


def test_corrective_replay_cannot_republish_its_own_revoked_release_certificate(tmp_path):
    _, payload, first = prepared_repair(tmp_path)
    certificate = first["certificate"]
    raw = copy.deepcopy(certificate["body"]["engine_certificate"]["body"]["recipe"])
    raw.update(
        intent="correct",
        defect_kind="source_scope",
        evidence=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
    )
    before = copy.deepcopy((raw, certificate))

    result = assess(payload, raw, certificate=certificate)

    assert result["answer"] == "abstain", result
    assert not result.get("certificate"), result
    assert result["revoked_certificate_sha256"] == certificate["sha256"]
    assert result["disposition"] == "SUSPENDED_REVOKED_RELEASE"
    assert (raw, certificate) == before


def test_rehashed_snapshot_still_requires_a_matching_initial_replay(tmp_path):
    _, payload, _ = prepared_repair(tmp_path, initial(open_parent=True))
    view = payload["authoring_view"]
    view["assessment"]["answer"] = "yes"
    view["sha256"] = repair.digest({key: value for key, value in view.items() if key != "sha256"})
    result = assess(payload, edit())
    assert result["answer"] == "abstain" and not result.get("applied")


def test_rehashed_result_cannot_replace_the_replayed_initial_candidate(tmp_path):
    public, parent, target, job, result = collected(tmp_path)
    result["candidate"]["interpretation"] = "A forged saved interpretation."
    write(parent, result["candidate"])
    write(job / "result.json", result)
    done = read(job / "done.json")
    done["result_sha256"] = repair.digest(result)
    write(job / "done.json", done)
    with pytest.raises(ValueError):
        repair.prepare(
            public, parent, target, tmp_path / "repair", initial_job=job, development=True
        )


def test_initial_citation_rejection_cannot_become_an_authoring_parent(tmp_path):
    authored = initial()
    authored["rules"][0]["evidence"][0]["quote"] = "A quote absent from the supplied policy."
    public, parent, target, job, result = collected(tmp_path, authored)
    assert result["disposition"] == "INITIAL_REJECTED"
    with pytest.raises(ValueError):
        repair.prepare(
            public, parent, target, tmp_path / "repair", initial_job=job, development=True
        )


@pytest.mark.parametrize("shape", ["edit", "patch"])
def test_invalid_objection_quote_is_structured_and_preserves_a_certified_parent(tmp_path, shape):
    _, payload, first = prepared_repair(tmp_path)
    raw = corrected_edit() if shape == "edit" else patch_from_view(payload)
    raw.update(
        intent="correct",
        defect_kind="source_semantics",
        evidence=[dict(source="policy_text", quote="This quote does not appear in the policy.")],
    )
    before = copy.deepcopy(raw)
    result = assess(payload, raw, certificate=first["certificate"])
    assert result["answer"] == "yes" and result["certificate"] == first["certificate"]
    assert not result.get("applied") and result["errors"]
    assert raw == before


@pytest.mark.parametrize("view", [None, []])
@pytest.mark.parametrize("certified", [False, True])
def test_malformed_authoring_view_cannot_apply_or_invent_authority(tmp_path, view, certified):
    _, payload, first = prepared_repair(tmp_path)
    payload["authoring_view"] = view
    result = assess(payload, edit(), certificate=first["certificate"] if certified else None)
    assert not result.get("applied")
    assert result["answer"] == ("yes" if certified else "abstain")
    if certified:
        assert result["certificate"] == first["certificate"]
    else:
        assert not result.get("certificate")


def test_repeated_quote_options_include_exact_unique_context_owned_by_source():
    public = dict(
        booking.PUBLIC,
        policy_text="Eligibility:\nshared condition\nFinancial support:\nshared condition\n",
    )
    options = repair.quote_options(public)
    policy_quotes = [item["quote"] for item in options if item["source"] == "policy_text"]
    assert policy_quotes
    assert any("shared condition" in text and "Eligibility:" in text for text in policy_quotes)
    assert all(public[item["source"]].count(item["quote"]) == 1 for item in options)
    assert all(set(item) == {"source", "quote"} for item in options)


def test_unique_context_is_authorable_while_ambiguous_short_quote_still_fails():
    repeated = "Members with a current card may book a room."
    public = dict(
        booking.PUBLIC,
        policy_text=f"Eligibility:\n{repeated}\nFinancial support:\n{repeated}\n",
    )
    target = repair.evaluation.seal_target(public, prior.sealed()["target"])
    authored = initial()
    failed = repair.assess_initial(public, authored, sealed_target=target)
    assert failed["answer"] == "abstain" and failed["disposition"] == "INITIAL_REJECTED"
    assert "ambiguous" in failed["errors"][0]
    contextual = next(
        item
        for item in repair.quote_options(public)
        if item["source"] == "policy_text" and repeated in item["quote"]
    )
    authored["rules"][0]["evidence"] = [contextual]
    valid = repair.assess_initial(public, authored, sealed_target=target)
    assert valid["answer"] == "yes" and valid["applied"], valid


def test_explicit_observed_fact_and_owned_uncertainty_resolution_release_open_parent(tmp_path):
    job, payload, first = prepared_repair(tmp_path, initial(open_parent=True))
    raw = dict(
        action="edit",
        intent="correct",
        defect_kind="observation_support",
        reason="Ground the current-card circumstance supplied by the literal question.",
        evidence=[dict(source="question", quote="my current card")],
        observation_operations=[
            dict(
                operation="add",
                observation=initial()["observations"][1],
                reason="The question explicitly describes this as the speaker's current card.",
            )
        ],
        uncertainties=[],
        uncertainty_reason=dict(
            reason="The previously unobserved card status is now grounded from the question.",
            evidence=[dict(source="question", quote="my current card")],
        ),
    )
    assert first["answer"] == "abstain"
    write(job / "response.json", raw)
    repair.collect(job)
    result = read(job / "result.json")
    assert result["answer"] == "yes" and result["applied"], result
    assert result["certificate"]
    repair.verify_certificate(
        payload["public"], result["candidate"], payload["sealed_target"], result["certificate"]
    )
    raw["uncertainty_reason"]["evidence"] = [
        dict(source="policy_text", quote=booking.PUBLIC["policy_text"])
    ]
    rejected = assess(payload, raw)
    assert rejected["answer"] == "abstain" and not rejected.get("applied")


def test_query_edit_repairs_provisional_polarity_with_explicit_owned_evidence(tmp_path):
    wrong = initial()
    wrong["queries"][0]["affirmative_query"] = booking.neg(booking.ref("can_book"))
    _, payload, first = prepared_repair(tmp_path, wrong)
    assert first["answer"] == "no"
    raw = dict(
        action="edit",
        intent="correct",
        defect_kind="query_meaning",
        reason="YES affirms booking permission; the inherited query negated it.",
        evidence=[dict(source="question", quote=booking.PUBLIC["question"])],
        query_operations=[
            dict(
                part_id="booking",
                affirmative_query=booking.ref("can_book"),
                reason="Bind the permission affirmed by the question.",
                evidence=[dict(source="question", quote=booking.PUBLIC["question"])],
            )
        ],
    )
    result = assess(payload, raw)
    assert result["answer"] == "yes" and result["applied"], result
    raw["query_operations"][0]["evidence"] = [
        dict(source="policy_text", quote=booking.PUBLIC["policy_text"])
    ]
    rejected = assess(payload, raw)
    assert rejected["answer"] == "abstain" and not rejected.get("applied")
