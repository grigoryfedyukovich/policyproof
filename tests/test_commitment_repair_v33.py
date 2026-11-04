import copy
import json

import pytest
import test_commitment_repair as fixture
import test_commitment_repair_v32 as v32fixture
import test_repair_evaluation as evaluation_fixture

from bench import commitment_repair_v33 as repair


def sealed(public=None, target=None):
    return repair.evaluation.seal_target(
        public or fixture.PUBLIC, target or evaluation_fixture.target()
    )


def proposal(parent=None):
    raw = v32fixture.proposal(parent)
    return dict(
        action="patch",
        intent=raw["action"],
        defect_kind=raw["defect_kind"],
        reason=raw["reason"],
        evidence=raw["evidence"],
        declaration_operations=[],
        rules=raw["formula"]["rules"],
        observations=[dict(origin="external_fact", **o) for o in raw["observations"]],
        queries=[dict(part_id="booking", affirmative_query=raw["formula"]["query"])],
        outputs=raw["formula"]["outputs"],
        interpretation=raw["formula"]["interpretation"],
    )


def assess(raw=None, parent=None, **kwargs):
    return repair.assess(
        fixture.PUBLIC,
        parent or fixture.parent(),
        raw or proposal(),
        sealed_target=sealed(),
        **kwargs,
    )


def test_ledger_compiles_premise_and_receipt_replays_without_mutating_inputs():
    raw, parent = proposal(), fixture.parent()
    before = copy.deepcopy((raw, parent))
    result = assess(raw, parent)
    assert result["applied"], result
    assert result["answer"] == "yes"
    assert result["validation_stage"] == "complete"
    certificate = result["certificate"]
    retained = assess(
        dict(action="retain", certificate_sha256=certificate["sha256"]),
        result["candidate"],
        certificate=certificate,
    )
    assert retained["answer"] == "yes" and not retained["newly_validated"]
    assert repair.canonical(retained["candidate"]) == repair.canonical(result["candidate"])
    assert (raw, parent) == before


def test_initial_generation_already_has_the_complete_ledger_and_replayable_parent():
    raw = proposal()
    initial = {k: raw[k] for k in ("rules", "observations", "queries", "outputs", "interpretation")}
    initial.update(action="initial", declarations=fixture.parent()["declarations"])
    result = repair.assess_initial(fixture.PUBLIC, initial, sealed_target=sealed())
    assert result["answer"] == "yes" and result["kind"] == "initial", result
    assert result["certificate"]["body"]["observations"] == result["observations"]
    repair.verify_certificate(fixture.PUBLIC, result["candidate"], sealed(), result["certificate"])
    initial["observations"][0]["origin"] = "reported_belief"
    assert (
        repair.assess_initial(fixture.PUBLIC, initial, sealed_target=sealed())["answer"]
        == "abstain"
    )


def test_provisional_parent_and_forged_or_stale_receipts_cannot_authorize_retain():
    assert assess(dict(action="retain", certificate_sha256="0" * 64))["answer"] == "abstain"
    good = assess()
    certificate = good["certificate"]
    forged = copy.deepcopy(certificate)
    forged["body"]["answer"] = "no"
    forged["sha256"] = repair.digest(forged["body"])
    result = assess(
        dict(action="retain", certificate_sha256=forged["sha256"]),
        good["candidate"],
        certificate=forged,
    )
    assert result["answer"] == "abstain" and "replay failed" in result["errors"][0]
    stale = copy.deepcopy(certificate)
    stale["body"]["source_identity"] = {}
    stale["sha256"] = repair.digest(stale["body"])
    assert (
        assess(
            dict(action="retain", certificate_sha256=stale["sha256"]),
            good["candidate"],
            certificate=stale,
        )["answer"]
        == "abstain"
    )


def test_suspension_withholds_but_malformed_edit_preserves_validated_release():
    good = assess()
    certificate = good["certificate"]
    suspended = assess(
        dict(
            action="suspend",
            defect_kind="source_semantics",
            reason="Possible exception omitted.",
            evidence=[dict(source="policy_text", quote=fixture.PUBLIC["policy_text"])],
        ),
        good["candidate"],
        certificate=certificate,
    )
    assert suspended["revoked_certificate_sha256"] == certificate["sha256"]
    assert suspended["answer"] == "abstain"
    retain = dict(action="retain", certificate_sha256=certificate["sha256"])
    assert (
        assess(retain, good["candidate"], certificate=certificate, revoked=[certificate["sha256"]])[
            "answer"
        ]
        == "abstain"
    )
    bad = assess({"action": "patch"}, good["candidate"], certificate=certificate)
    assert bad["parent"] == good["candidate"] and bad["answer"] == "yes"
    assert bad["disposition"] == "REJECTED_CHILD_VALIDATED_PARENT"
    objection = assess(
        dict(
            action="patch",
            defect_kind="source_scope",
            evidence=[dict(source="policy_text", quote=fixture.PUBLIC["policy_text"])],
        ),
        good["candidate"],
        certificate=certificate,
    )
    assert objection["answer"] == "abstain"
    assert objection["revoked_certificate_sha256"] == certificate["sha256"]


def test_inherited_facts_and_rules_use_bound_certified_entries():
    good = assess()
    cert, parent = good["certificate"], good["candidate"]
    raw = proposal()
    raw.pop("rules")
    raw["observations"] = [
        dict(origin="validated_parent_fact", fact_id=repair._fact_id(parent, f))
        for f in cert["body"]["observations"]
    ]
    result = assess(raw, parent, certificate=cert)
    assert result["applied"] and result["answer"] == "yes", result
    assert assess(raw, parent)["answer"] == "abstain"
    raw["observations"][0]["fact_id"] = "0" * 64
    assert "foreign validated fact" in assess(raw, parent, certificate=cert)["errors"][0]


def test_reported_policy_belief_cannot_be_an_executable_fact():
    raw = proposal()
    raw["observations"][0]["origin"] = "policy_conclusion"
    assert assess(raw)["answer"] == "abstain"
    raw = proposal()
    raw["reported_claims"] = [
        dict(
            origin="policy_conclusion",
            interpretation="I believe I may book.",
            evidence=[dict(source="question", quote=fixture.PUBLIC["question"])],
        )
    ]
    baseline = assess()
    changed = assess(raw)
    assert changed["answer"] == baseline["answer"] == "yes"
    assert changed["candidate"]["premise"] == baseline["candidate"]["premise"]


def test_compound_question_cannot_lose_a_part_and_polarity_is_operator_applied():
    t = evaluation_fixture.target()
    second = copy.deepcopy(t["identity"]["parts"][0])
    second.update(part_id="other", polarity="negative")
    t["identity"].update(composition="all", parts=[t["identity"]["parts"][0], second])
    capsule = sealed(target=t)
    raw = proposal()
    missing = repair.assess(fixture.PUBLIC, fixture.parent(), raw, sealed_target=capsule)
    assert "every frozen target part" in missing["errors"][0]
    raw["queries"].append(dict(part_id="other", affirmative_query=fixture.ref("can_book")))
    raw.update(
        intent="correct",
        defect_kind="query_meaning",
        evidence=[dict(source="question", quote=fixture.PUBLIC["question"])],
        reasons=[
            dict(
                component="query",
                component_id="query",
                reason="Bind both opposed parts.",
                evidence=[dict(source="question", quote=fixture.PUBLIC["question"])],
            )
        ],
    )
    result = repair.assess(fixture.PUBLIC, fixture.parent(), raw, sealed_target=capsule)
    assert result["answer"] == "no", result


def test_relevant_and_irrelevant_unknowns_reach_robustness_without_claiming_absence_quote():
    public, parent, oldraw = v32fixture.failed_prerequisite_fixture()
    t = evaluation_fixture.target()
    t["identity"]["parts"][0].update(
        action=dict(source="question", quote="book"),
        scope=[dict(source="question", quote=public["question"])],
    )
    raw = dict(
        action="patch",
        intent="retain",
        defect_kind="none",
        reason="Failed required membership.",
        rules=oldraw["formula"]["rules"],
        observations=[dict(origin="external_fact", **f) for f in oldraw["observations"]],
        queries=[dict(part_id="booking", affirmative_query=fixture.ref("can_book"))],
        outputs=["can_book"],
        interpretation="Literal permission.",
        uncertainties=[
            dict(
                kind="primitive_fact",
                uncertainty_id="card",
                affected_symbol_ids=["current"],
                issue="Card status not supplied.",
                missingness="not_supplied",
                policy_context=[dict(source="policy_text", quote=public["policy_text"])],
            )
        ],
    )
    result = repair.assess(public, parent, raw, sealed_target=sealed(public, t))
    assert result["answer"] == "no" and result["applied"], result
    assert result["uncertainty_receipts"][0]["result"] == "irrelevant_within_encoding"
    # If the required membership instead holds, the unobserved card matters.
    public2 = dict(public, scenario="I am a member.")
    parent2 = copy.deepcopy(parent)
    parent2["premise"] = fixture.ref("member")
    raw2 = copy.deepcopy(raw)
    raw2["observations"] = [
        dict(
            origin="external_fact",
            assertion=fixture.ref("member"),
            evidence=[dict(source="scenario", quote=public2["scenario"])],
            interpretation="Member.",
        )
    ]
    relevant = repair.assess(public2, parent2, raw2, sealed_target=sealed(public2, t))
    assert relevant["answer"] == "abstain"
    assert relevant["uncertainty_receipts"][0]["result"] != "irrelevant_within_encoding"


def test_source_uncertainty_is_still_blocking_and_schema_owns_sources():
    raw = proposal()
    raw["uncertainties"] = [
        dict(
            kind="source_scope",
            uncertainty_id="scope",
            issue="Scope not established.",
            evidence=[dict(source="policy_text", quote=fixture.PUBLIC["policy_text"])],
        )
    ]
    assert assess(raw)["disposition"] == "NEEDS_SEMANTIC_REVIEW"
    raw["uncertainties"][0]["evidence"][0]["source"] = "scenario"
    assert assess(raw)["validation_stage"] == "structure"
    schema = repair.REPLY.json_schema()
    repair.base.check_schema(schema)
    primitive = schema["$defs"]["PrimitiveUncertainty"]
    assert "affected_symbol_ids" in primitive["required"]
    assert "affected_rule_ids" not in primitive["properties"]
    assert "premise" not in schema["$defs"]["Patch"]["properties"]


def test_empty_ledger_does_not_inherit_uncertified_parent_facts():
    raw = proposal()
    raw["observations"] = []
    raw.update(
        intent="correct",
        defect_kind="observation_support",
        evidence=[dict(source="scenario", quote=fixture.PUBLIC["scenario"])],
    )
    result = assess(raw)
    assert result["answer"] == "abstain" and not result["applied"]


@pytest.mark.parametrize(
    "uncertainty",
    [
        dict(
            kind="primitive_fact",
            uncertainty_id="u",
            issue="Missing.",
            missingness="not_supplied",
            affected_symbol_ids=[],
        ),
        dict(
            kind="primitive_fact",
            uncertainty_id="u",
            issue="Missing.",
            missingness="not_supplied",
            affected_symbol_ids=["member"],
            affected_rule_ids=["booking"],
        ),
        dict(
            kind="source_rule",
            uncertainty_id="u",
            issue="Rule uncertain.",
            affected_rule_ids=[],
            evidence=[dict(source="policy_text", quote="text")],
        ),
        dict(
            kind="target_meaning",
            uncertainty_id="u",
            issue="Target uncertain.",
            evidence=[dict(source="scenario", quote="text")],
        ),
    ],
)
def test_union_contract_rejects_the_previously_hidden_invalid_shapes(uncertainty):
    raw = proposal()
    raw["uncertainties"] = [uncertainty]
    with pytest.raises(ValueError):
        repair.REPLY.validate_python(raw)


def test_numeric_domain_requires_policy_support_and_unknown_symbol_fails_closed():
    raw = proposal()
    raw["uncertainties"] = [
        dict(
            kind="primitive_fact",
            uncertainty_id="u",
            issue="Missing.",
            missingness="not_supplied",
            affected_symbol_ids=["absent"],
            domain=dict(
                expression=dict(op="bool", bool_value=True),
                policy_evidence=[],
                justification="No source.",
            ),
        )
    ]
    assert assess(raw)["validation_stage"] == "structure"
    raw["uncertainties"][0].pop("domain")
    result = assess(raw)
    assert result["answer"] == "abstain"
    assert result["uncertainty_receipts"][0]["result"] == "check_failed"


def test_targeted_grounding_adds_decisive_answer_and_source_repair_corrects_error():
    # Same query, supported fact missing from provisional parent's premise.
    parent = fixture.parent()
    parent["premise"] = fixture.ref("member")
    raw = proposal()
    result = assess(raw, parent)
    assert result["before"]["answer"] == "abstain"
    assert result["answer"] == "yes" and result["applied"], result
    # A wrongly reversed policy rule can be explicitly corrected, not frozen.
    parent = fixture.parent()
    parent["rules"][0]["assertion"]["consequent"] = fixture.neg(fixture.ref("can_book"))
    raw = proposal()
    raw.update(
        intent="correct",
        defect_kind="source_semantics",
        evidence=[dict(source="policy_text", quote="Members with a current card may book a room.")],
        reasons=[
            dict(
                component="rule",
                component_id="booking",
                reason="The source grants permission rather than forbidding it.",
                evidence=[
                    dict(source="policy_text", quote="Members with a current card may book a room.")
                ],
            )
        ],
    )
    result = assess(raw, parent)
    assert result["before"]["answer"] == "no"
    assert result["answer"] == "yes" and result["applied"], result


def test_open_diagnostic_agenda_uses_live_inputs_without_turning_witnesses_into_facts():
    parent = fixture.parent()
    parent["premise"] = fixture.ref("member")
    raw = proposal(parent)
    raw["observations"] = raw["observations"][:1]
    result = assess(raw, parent)
    assert result["applied"] and result["answer"] == "abstain"
    agenda = repair.repair_agenda(result)
    assert agenda["owner"] == "grounding_or_source_route"
    assert agenda["unobserved_live_input_ids"] == ["current"]
    # Two selected SAT witnesses need not differ on every material input. In a
    # one-way grant theory, permission can also be open because routes are
    # incomplete. Never manufacture a grounding value from these witnesses.
    assert set(agenda["witness_differing_input_ids"]) <= {"current"}
    assert result["after"]["yes"]["status"] == result["after"]["no"]["status"] == "sat"
    assert "observations" not in agenda


def test_unsupported_fact_withdrawal_can_open_a_previously_decisive_encoding():
    raw = proposal()
    parent = repair.v1._formula(fixture.parent())
    raw["observations"] = raw["observations"][:1]
    current_id = next(
        f["prior_fact_id"]
        for f in repair.old._inventory(parent)["prior_facts"]
        if repair.v1.refs(f["assertion"]) == {"current"}
    )
    raw.update(
        intent="correct",
        defect_kind="observation_support",
        evidence=[dict(source="question", quote="my current card")],
        withdrawals=[
            dict(
                prior_fact_id=current_id,
                reason="Review the unsupported current-card presupposition.",
                evidence=[dict(source="question", quote="my current card")],
            )
        ],
    )
    result = assess(raw, parent)
    assert result["applied"] and result["answer"] == "abstain", result


def test_native_prepare_collect_idempotence_and_first_bytes(tmp_path):
    public, parent, target = [
        tmp_path / name for name in ("public.json", "parent.json", "target.json")
    ]
    for path, value in ((public, fixture.PUBLIC), (parent, fixture.parent()), (target, sealed())):
        path.write_text(json.dumps(value))
    job = tmp_path / "job"
    repair.prepare(
        public, parent, target, job, development=True, requested_model="synthetic-no-model-call"
    )
    (job / "response.json").write_bytes(json.dumps(proposal()).encode() + b"\\n")
    result = repair.collect(job)
    assert result["answer"] == "yes", result
    assert repair.collect(job) == result
    (job / "parsed-response.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="intermediate"):
        repair.collect(job)


def test_native_transport_failure_keeps_only_a_replayed_validated_parent(tmp_path):
    good = assess()
    values = dict(
        public=fixture.PUBLIC,
        parent=good["candidate"],
        target=sealed(),
        certificate=good["certificate"],
    )
    paths = {}
    for name, value in values.items():
        paths[name] = tmp_path / (name + ".json")
        paths[name].write_text(json.dumps(value))
    for certified in (False, True):
        job = tmp_path / ("certified" if certified else "provisional")
        repair.prepare(
            paths["public"],
            paths["parent"],
            paths["target"],
            job,
            certificate_path=paths["certificate"] if certified else None,
            development=True,
            requested_model="synthetic-no-model-call",
        )
        (job / "response.json").write_bytes(b"not-json")
        result = repair.collect(job)
        assert result["answer"] == ("yes" if certified else "abstain")
        assert result["transport_receipt"]["status"] == "rejected"
        assert not result["applied"] and not result["newly_validated"]
        assert repair.collect(job) == result
