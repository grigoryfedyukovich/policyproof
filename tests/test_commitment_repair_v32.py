"""Parent-bound materialization, uncertainty robustness and exact transport."""

import copy
import hashlib
import json

import pytest
import test_commitment_repair as base_fixture
import test_commitment_repair_v3 as v3_fixture

from bench import commitment_repair_v31 as historical
from bench import commitment_repair_v32 as repair


def ref(symbol):
    return {"op": "ref", "symbol_id": symbol}


def neg(value):
    return {"op": "not", "arg": value}


def both(*values):
    return {"op": "and", "args": list(values)}


def implies(left, right):
    return {"op": "implies", "antecedent": left, "consequent": right}


def quote(source, text=None, public=None):
    public = public or base_fixture.PUBLIC
    return {"source": source, "quote": text or public[source]}


def proposal(parent=None):
    raw = v3_fixture.proposal(parent)
    raw.pop("unresolved")
    raw["formula"]["declaration_operations"] = []
    raw["formula"].pop("declarations")
    return raw


def test_omitted_declarations_are_byte_identical_and_inputs_are_immutable():
    parent = base_fixture.parent()
    raw = proposal(parent)
    before = copy.deepcopy((base_fixture.PUBLIC, parent, raw))
    result = repair.assess(base_fixture.PUBLIC, parent, raw)
    assert result["applied"] and result["answer"] == "yes"
    assert result["materialization_receipt"]["child_sha256"] == repair.digest(
        repair.v1._formula(parent)
    )
    assert result["materialization_receipt"]["unchanged_declarations"] == [
        "member",
        "current",
        "can_book",
    ]
    assert (base_fixture.PUBLIC, parent, raw) == before


def test_apostrophe_metadata_is_retained_instead_of_reauthored():
    parent = base_fixture.parent()
    parent["declarations"][0]["description"] = "The applicant’s membership is current."
    result = repair.assess(base_fixture.PUBLIC, parent, proposal(parent))
    assert result["applied"]
    assert result["materialization_receipt"]["child_sha256"] == repair.digest(
        repair.v1._formula(parent)
    )


def changed_decision_proposal():
    raw = proposal()
    raw.update(
        action="correct",
        defect_kind="source_semantics",
        evidence=[quote("policy_text", "Members with a current card may book a room.")],
    )
    declaration = copy.deepcopy(base_fixture.parent()["declarations"][2])
    declaration["description"] = "Literal room-booking permission."
    raw["formula"]["declaration_operations"] = [
        {
            "operation": "replace",
            "symbol_id": "can_book",
            "declaration": declaration,
            "reason": "Clarify the cited decision meaning.",
            "evidence": [
                quote("policy_text", "Members with a current card may book a room."),
                quote("question"),
            ],
            "acknowledgements": [
                {"component": "symbol", "component_id": "can_book"},
            ],
        }
    ]
    return raw


def test_changed_symbol_requires_query_and_unchanged_affected_rule_acknowledgements():
    raw = changed_decision_proposal()
    rejected = repair.assess(base_fixture.PUBLIC, base_fixture.parent(), raw)
    assert not rejected["applied"]
    assert "receipt preflight failed" in rejected["errors"][0]
    assert '["query","query"]' in rejected["errors"][0]
    assert '["rule","booking"]' in rejected["errors"][0]

    raw["formula"]["declaration_operations"][0]["acknowledgements"].extend(
        [
            {"component": "query", "component_id": "query"},
            {"component": "rule", "component_id": "booking"},
        ]
    )
    accepted = repair.assess(base_fixture.PUBLIC, base_fixture.parent(), raw)
    assert accepted["applied"] and accepted["errors"] == []
    assert accepted["materialization_receipt"]["operations"] == [
        {"operation": "replace", "symbol_id": "can_book", "acknowledgement_count": 3}
    ]


def parent_with_redundant_fact():
    parent = base_fixture.parent()
    parent["rules"][0]["assertion"] = implies(ref("member"), ref("can_book"))
    return parent


def withdrawn_current_proposal(parent):
    raw = proposal(parent)
    raw.update(
        action="correct",
        defect_kind="observation_support",
        evidence=[quote("question", "my current card")],
    )
    raw["formula"]["premise"] = ref("member")
    raw["observations"] = raw["observations"][:1]
    current = next(
        item
        for item in repair._inventory(repair.v1._formula(parent))["prior_facts"]
        if repair.v1.refs(item["assertion"]) == {"current"}
    )
    raw["withdrawals"] = [
        {
            "prior_fact_id": current["prior_fact_id"],
            "reason": "The condition is not an asserted observation.",
            "evidence": [quote("question", "my current card")],
        }
    ]
    return raw, current


def test_parent_scoped_fact_id_resolves_exact_assertion_and_foreign_id_fails():
    parent = parent_with_redundant_fact()
    raw, current = withdrawn_current_proposal(parent)
    result = repair.assess(base_fixture.PUBLIC, parent, raw)
    assert result["applied"] and result["answer"] == "yes"
    assert current["prior_fact_id"] != current["legacy_fact_sha256"]
    assert ["fact", current["prior_fact_id"]] in result["receipt_preflight"]["required_changes"]

    foreign = copy.deepcopy(parent)
    foreign["interpretation"] += " Foreign binding."
    foreign_id = next(
        item["prior_fact_id"]
        for item in repair._inventory(repair.v1._formula(foreign))["prior_facts"]
        if repair.v1.refs(item["assertion"]) == {"current"}
    )
    raw["withdrawals"][0]["prior_fact_id"] = foreign_id
    rejected = repair.assess(base_fixture.PUBLIC, parent, raw)
    assert not rejected["applied"] and "receipt preflight failed" in rejected["errors"][0]


def failed_prerequisite_fixture():
    public = {
        "id": "failed-prerequisite",
        "policy_text": "Booking requires membership and a current card.",
        "scenario": "I am not a member.",
        "question": "May I book if my card is current?",
    }
    declarations = [
        {
            "symbol_id": symbol,
            "sort": "Bool",
            "role": role,
            "description": description,
        }
        for symbol, role, description in (
            ("member", "fact", "The applicant is a member."),
            ("current", "fact", "The card is current."),
            ("can_book", "decision", "The applicant may book."),
        )
    ]
    parent = {
        "declarations": declarations,
        "rules": [
            {
                "rule_id": "necessary_membership",
                "assertion": implies(ref("can_book"), both(ref("member"), ref("current"))),
                "evidence": [
                    base_fixture.cite(
                        "policy_text",
                        "Booking requires membership and a current card.",
                        public,
                        typed=False,
                    )
                ],
            }
        ],
        "premise": neg(ref("member")),
        "query": ref("can_book"),
        "outputs": ["can_book"],
        "interpretation": "Literal booking permission.",
    }
    raw = {
        "action": "retain",
        "defect_kind": "none",
        "reason": "Retain the source-grounded negative result.",
        "evidence": [],
        "formula": {
            "declaration_operations": [],
            "rules": [
                {
                    "rule_id": "necessary_membership",
                    "assertion": implies(ref("can_book"), both(ref("member"), ref("current"))),
                    "evidence": [quote("policy_text", public=public)],
                }
            ],
            "premise": neg(ref("member")),
            "query": ref("can_book"),
            "outputs": ["can_book"],
            "interpretation": "Literal booking permission.",
        },
        "observations": [
            {
                "assertion": neg(ref("member")),
                "evidence": [quote("scenario", public=public)],
                "interpretation": "The applicant is not a member.",
            }
        ],
        "target": {
            "meaning": "May the applicant book?",
            "mode": "permission",
            "actor": "applicant",
            "scope": "booking",
            "alignment": "exact",
            "question_evidence": [quote("question", public=public)],
            "alternatives": [],
        },
        "rationales": [],
        "withdrawals": [],
        "factual_readings": [],
        "uncertainties": [
            {
                "uncertainty_id": "card_status",
                "kind": "primitive_fact",
                "issue": "The condition does not assert the actual card status.",
                "evidence": [quote("question", "card is current", public)],
                "affected_symbol_ids": ["current"],
            }
        ],
    }
    return public, parent, raw


def test_failed_necessary_condition_proves_boolean_fact_irrelevant():
    public, parent, raw = failed_prerequisite_fixture()
    result = repair.assess(public, parent, raw)
    assert result["applied"] and result["answer"] == "no"
    receipt = result["uncertainty_receipts"][0]
    assert receipt["result"] == "irrelevant_within_encoding"
    assert receipt["robustness_checks"]["pointwise_extension"]["status"] == "proved"
    assert receipt["robustness_budget"]["used_solver_checks"] == 3


def test_correlated_boolean_domain_is_proved_without_cartesian_sampling():
    public, parent, raw = failed_prerequisite_fixture()
    extra = {
        "symbol_id": "second_card_flag",
        "sort": "Bool",
        "role": "fact",
        "description": "A correlated card-status flag.",
    }
    parent["declarations"].append(extra)
    raw["uncertainties"][0]["affected_symbol_ids"].append("second_card_flag")
    raw["uncertainties"][0]["domain"] = {
        "op": "eq",
        "left": ref("current"),
        "right": ref("second_card_flag"),
    }
    result = repair.assess(public, parent, raw)
    assert result["applied"] and result["answer"] == "no"
    receipt = result["uncertainty_receipts"][0]
    assert receipt["result"] == "irrelevant_within_encoding"
    assert receipt["domain_kind"] == "source_cited_encoded_domain"


def test_validated_factual_reading_is_fully_bound_before_release():
    public, parent, raw = failed_prerequisite_fixture()
    reading = {
        "reading_id": "current_card_true",
        "meaning": "The condition is read as asserting current-card status.",
        "premise": both(neg(ref("member")), ref("current")),
        "observations": [
            *raw["observations"],
            {
                "assertion": ref("current"),
                "evidence": [quote("question", "card is current", public)],
                "interpretation": "The card is current under this reading.",
            },
        ],
        "withdrawals": [],
        "evidence": [quote("question", "card is current", public)],
        "unresolved": True,
    }
    raw["factual_readings"] = [reading]
    raw["uncertainties"][0]["factual_reading_ids"] = ["current_card_true"]
    result = repair.assess(public, parent, raw)
    assert result["applied"] and result["answer"] == "no"
    receipt = result["uncertainty_receipts"][0]
    normalized = repair.FactualReading.model_validate(reading).model_dump(mode="json")
    assert receipt["factual_reading_sha256"] == [repair.digest(normalized)]
    assert receipt["factual_reading_checks"][0]["diagnostic"]["answer"] == "no"


def test_unbound_unresolved_factual_reading_is_rejected_by_schema():
    public, _, raw = failed_prerequisite_fixture()
    raw["factual_readings"] = [
        {
            "reading_id": "unbound",
            "meaning": "An unresolved reading.",
            "premise": raw["formula"]["premise"],
            "observations": raw["observations"],
            "withdrawals": [],
            "evidence": [quote("question", public=public)],
            "unresolved": True,
        }
    ]
    with pytest.raises(ValueError, match="unresolved factual reading"):
        repair.RepairReply.model_validate(raw)


def test_resolved_factual_reading_cannot_bypass_structured_review():
    public, _, raw = failed_prerequisite_fixture()
    raw["factual_readings"] = [
        {
            "reading_id": "silently_resolved",
            "meaning": "A reading without an independent resolution receipt.",
            "premise": raw["formula"]["premise"],
            "observations": raw["observations"],
            "withdrawals": [],
            "evidence": [quote("question", public=public)],
            "unresolved": False,
        }
    ]
    with pytest.raises(ValueError):
        repair.RepairReply.model_validate(raw)


def test_material_validated_factual_reading_blocks_release():
    public, parent, raw = failed_prerequisite_fixture()
    raw["factual_readings"] = [
        {
            "reading_id": "membership_true",
            "meaning": "The membership statement is read with the opposite polarity.",
            "premise": ref("member"),
            "observations": [
                {
                    "assertion": ref("member"),
                    "evidence": [quote("scenario", public=public)],
                    "interpretation": "Membership is asserted under this reading.",
                }
            ],
            "withdrawals": [
                {
                    "assertion": neg(ref("member")),
                    "reason": "Use the alternative polarity for this reading.",
                    "evidence": [quote("scenario", public=public)],
                }
            ],
            "evidence": [quote("scenario", public=public)],
            "unresolved": True,
        }
    ]
    raw["uncertainties"][0]["factual_reading_ids"] = ["membership_true"]
    result = repair.assess(public, parent, raw)
    assert not result["applied"] and result["answer"] == "abstain"
    receipt = result["uncertainty_receipts"][0]
    assert receipt["result"] == "material"
    assert receipt["material_factual_reading_ids"] == ["membership_true"]


def test_satisfied_condition_leaves_other_prerequisite_open_and_withholds():
    public, parent, raw = failed_prerequisite_fixture()
    parent["premise"] = ref("member")
    raw["formula"]["premise"] = ref("member")
    raw["observations"] = [
        {
            "assertion": ref("member"),
            "evidence": [quote("scenario", public=public)],
            "interpretation": "Synthetic asserted membership.",
        }
    ]
    result = repair.assess(public, parent, raw)
    assert not result["applied"] and result["answer"] == "abstain"
    assert result["after"]["finding"] == "OPEN"


def test_uncertain_fact_cannot_remain_asserted_in_candidate_premise():
    raw = proposal()
    raw["uncertainties"] = [
        {
            "uncertainty_id": "card_status",
            "kind": "primitive_fact",
            "issue": "Treat the current-card phrase as uncertain.",
            "evidence": [quote("question", "my current card")],
            "affected_symbol_ids": ["current"],
        }
    ]
    result = repair.assess(base_fixture.PUBLIC, base_fixture.parent(), raw)
    assert result["disposition"] == "NEEDS_FACT_REVIEW"
    assert result["uncertainty_receipts"][0]["result"] == "check_failed"
    assert "remains asserted" in result["uncertainty_receipts"][0]["reason"]


def numeric_hole_fixture():
    public = {
        "id": "numeric-hole",
        "policy_text": "Approval is recorded. The score cannot equal five.",
        "scenario": "No score is supplied.",
        "question": "Is approval recorded when the score is between zero and ten?",
    }
    declarations = [
        {"symbol_id": "score", "sort": "Int", "role": "fact", "description": "Score."},
        {
            "symbol_id": "approved",
            "sort": "Bool",
            "role": "decision",
            "description": "Approval is recorded.",
        },
    ]
    ne_five = {
        "op": "ne",
        "left": ref("score"),
        "right": {"op": "int", "int_value": 5},
    }
    parent = {
        "declarations": declarations,
        "rules": [
            {
                "rule_id": "approval",
                "assertion": ref("approved"),
                "evidence": [base_fixture.cite("policy_text", public=public, typed=False)],
            },
            {
                "rule_id": "not_five",
                "assertion": ne_five,
                "evidence": [base_fixture.cite("policy_text", public=public, typed=False)],
            },
        ],
        "premise": {"op": "bool", "bool_value": True},
        "query": ref("approved"),
        "outputs": ["approved"],
        "interpretation": "Recorded approval.",
    }
    raw = {
        "action": "retain",
        "defect_kind": "none",
        "reason": "Keep the executable source encoding.",
        "evidence": [],
        "formula": {
            "declaration_operations": [],
            "rules": [
                {
                    "rule_id": "approval",
                    "assertion": ref("approved"),
                    "evidence": [quote("policy_text", public=public)],
                },
                {
                    "rule_id": "not_five",
                    "assertion": ne_five,
                    "evidence": [quote("policy_text", public=public)],
                },
            ],
            "premise": {"op": "bool", "bool_value": True},
            "query": ref("approved"),
            "outputs": ["approved"],
            "interpretation": "Recorded approval.",
        },
        "observations": [],
        "target": {
            "meaning": "Is approval recorded?",
            "mode": "fact",
            "actor": "applicant",
            "scope": "recorded approval",
            "alignment": "exact",
            "question_evidence": [quote("question", public=public)],
            "alternatives": [],
        },
        "rationales": [],
        "withdrawals": [],
        "factual_readings": [],
        "uncertainties": [
            {
                "uncertainty_id": "score_range",
                "kind": "primitive_fact",
                "issue": "The score may be any integer in the stated range.",
                "evidence": [quote("question", "between zero and ten", public)],
                "affected_symbol_ids": ["score"],
                "domain": both(
                    {
                        "op": "ge",
                        "left": ref("score"),
                        "right": {"op": "int", "int_value": 0},
                    },
                    {
                        "op": "le",
                        "left": ref("score"),
                        "right": {"op": "int", "int_value": 10},
                    },
                ),
            }
        ],
    }
    return public, parent, raw


def test_numeric_interior_inconsistency_cannot_create_vacuous_release():
    public, parent, raw = numeric_hole_fixture()
    result = repair.assess(public, parent, raw)
    assert result["disposition"] == "NEEDS_FACT_REVIEW"
    receipt = result["uncertainty_receipts"][0]
    assert receipt["result"] == "check_failed"
    assert receipt["robustness_checks"]["pointwise_extension"]["status"] == "counterexample"
    assert receipt["robustness_checks"]["pointwise_extension"]["affected_values"] == {"score": "5"}


def test_shared_robustness_budget_exhaustion_fails_closed():
    public, parent, raw = failed_prerequisite_fixture()
    result = repair.assess(public, parent, raw, robustness_check_budget=1)
    receipt = result["uncertainty_receipts"][0]
    assert not result["applied"] and receipt["result"] == "check_failed"
    assert receipt["robustness_budget"]["used_solver_checks"] == 1
    assert receipt["robustness_checks"]["pointwise_extension"]["status"] == "budget_exhausted"


def test_solver_unknown_fails_closed(monkeypatch):
    public, parent, raw = failed_prerequisite_fixture()
    monkeypatch.setattr(
        repair._RobustnessBudget, "check", lambda self, *terms: {"status": "unknown"}
    )
    result = repair.assess(public, parent, raw)
    assert not result["applied"]
    assert result["uncertainty_receipts"][0]["result"] == "check_failed"


@pytest.mark.parametrize(
    "kind,source,affected",
    [
        ("source_rule", "policy_text", {"affected_rule_ids": ["booking"]}),
        ("source_scope", "policy_text", {}),
        ("target_meaning", "question", {}),
    ],
)
def test_source_and_target_uncertainty_remain_blocking(kind, source, affected):
    raw = proposal()
    raw["uncertainties"] = [
        {
            "uncertainty_id": "semantic_issue",
            "kind": kind,
            "issue": "This interpretation remains substantively uncertain.",
            "evidence": [quote(source)],
            **affected,
        }
    ]
    result = repair.assess(base_fixture.PUBLIC, base_fixture.parent(), raw)
    assert not result["applied"] and result["answer"] == "abstain"
    expected = "NEEDS_TARGET_REVIEW" if kind == "target_meaning" else "NEEDS_SOURCE_REVIEW"
    assert result["disposition"] == expected
    assert result["uncertainty_receipts"][0]["result"] == "unassessed"


@pytest.mark.parametrize(
    "kind,bad_source",
    [
        ("primitive_fact", "policy_text"),
        ("source_rule", "question"),
        ("source_scope", "scenario"),
        ("target_meaning", "policy_text"),
    ],
)
def test_uncertainty_source_ownership_is_schema_enforced(kind, bad_source):
    raw = proposal()
    record = {
        "uncertainty_id": "wrong_source",
        "kind": kind,
        "issue": "Wrong citation owner.",
        "evidence": [quote(bad_source)],
    }
    if kind == "primitive_fact":
        record["affected_symbol_ids"] = ["current"]
    if kind == "source_rule":
        record["affected_rule_ids"] = ["booking"]
    raw["uncertainties"] = [record]
    with pytest.raises(ValueError, match="inappropriate evidence source"):
        repair.RepairReply.model_validate(raw)


def test_transport_adapter_binds_raw_adapted_and_canonical_forms():
    plain = b'{ "value": "line\\ninside" }  \n'
    parsed, adapted, canonical, receipt = repair._decode_authored(plain)
    assert parsed == {"value": "line\ninside"} and adapted == plain
    assert receipt["adapter"] == "standard-json-whitespace"
    assert receipt["raw_sha256"] == receipt["adapted_sha256"]
    assert receipt["canonical_object_sha256"] == hashlib.sha256(canonical).hexdigest()

    raw = plain + b"\\n"
    parsed2, adapted2, canonical2, receipt2 = repair._decode_authored(raw)
    assert parsed2 == parsed and adapted2 == plain and canonical2 == canonical
    assert receipt2["adapter"] == repair.TRANSPORT_ADAPTER
    assert receipt2["raw_sha256"] != receipt2["adapted_sha256"]
    assert receipt2["canonical_object_sha256"] == receipt["canonical_object_sha256"]


@pytest.mark.parametrize(
    "raw",
    [
        b"[]",
        b"{}{}",
        b"{}junk",
        b"{}\\n\\n",
        b"{}\\n ",
        b'{"a":1,"a":2}',
        b'{"a":1,"\\u0061":2}',
    ],
)
def test_transport_rejects_nonobject_concatenation_trailers_and_duplicate_keys(raw):
    with pytest.raises((TypeError, UnicodeError, ValueError)):
        repair._decode_authored(raw)


@pytest.mark.parametrize(
    "raw",
    [
        '{"value":1}'.encode("utf-16"),
        '{"value":1}'.encode("utf-32"),
        b"\xef\xbb\xbf{}",
    ],
)
def test_transport_requires_strict_utf8_without_bom(raw):
    with pytest.raises((UnicodeError, ValueError)):
        repair._decode_authored(raw)


def test_collection_preserves_exact_transport_artifacts_and_seals(tmp_path, monkeypatch):
    public_path = tmp_path / "public.json"
    parent_path = tmp_path / "parent.json"
    public_path.write_text(json.dumps(base_fixture.PUBLIC))
    parent_path.write_text(json.dumps(base_fixture.parent()))
    job = tmp_path / "job"
    repair.prepare(
        public_path,
        job,
        parent_path=parent_path,
        development=True,
        requested_model="synthetic-no-model-call",
    )
    adapted = json.dumps(proposal()).encode() + b" \n"
    raw = adapted + b"\\n"
    (job / "response.json").write_bytes(raw)
    result = repair.collect(job)
    assert result["applied"] and result["transport_receipt"]["adapter"] == repair.TRANSPORT_ADAPTER
    assert (job / "captured-response.json").read_bytes() == raw
    assert (job / "adapted-response.json").read_bytes() == adapted
    assert json.loads((job / "parsed-response.json").read_bytes()) == proposal()

    monkeypatch.setattr(repair, "assess", lambda *args, **kwargs: pytest.fail("re-executed"))
    assert repair.collect(job) == result
    (job / "adapted-response.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="adapted response changed"):
        repair.collect(job)


def test_registered_source_drift_prevents_capture(tmp_path, monkeypatch):
    public_path = tmp_path / "public.json"
    parent_path = tmp_path / "parent.json"
    public_path.write_text(json.dumps(base_fixture.PUBLIC))
    parent_path.write_text(json.dumps(base_fixture.parent()))
    job = tmp_path / "job"
    repair.prepare(public_path, job, parent_path=parent_path, development=True)
    (job / "response.json").write_text(json.dumps(proposal()))
    monkeypatch.setattr(repair, "source_identity", lambda: {})
    with pytest.raises(ValueError, match="source/environment/transport changed"):
        repair.collect(job)
    assert not (job / "captured-response.json").exists()


def prepared_job(tmp_path):
    public_path = tmp_path / "public.json"
    parent_path = tmp_path / "parent.json"
    public_path.write_text(json.dumps(base_fixture.PUBLIC))
    parent_path.write_text(json.dumps(base_fixture.parent()))
    job = tmp_path / "job"
    repair.prepare(public_path, job, parent_path=parent_path, development=True)
    (job / "response.json").write_text(json.dumps(proposal()))
    return job


def test_completed_collection_does_not_recreate_deleted_capture(tmp_path):
    job = prepared_job(tmp_path)
    repair.collect(job)
    (job / "captured-response.json").unlink()
    with pytest.raises(ValueError, match="captured response is missing"):
        repair.collect(job)
    assert not (job / "captured-response.json").exists()


def test_post_parse_assessment_error_is_not_mislabeled_as_transport(tmp_path, monkeypatch):
    job = prepared_job(tmp_path)
    monkeypatch.setattr(
        repair,
        "assess",
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("operator failure")),
    )
    result = repair.collect(job)
    assert result["disposition"] == "ASSESSMENT_REJECTED"
    assert result["transport_receipt"]["status"] == "accepted"
    assert (job / "adapted-response.json").exists()
    assert repair.collect(job) == result


def test_import_does_not_mutate_historical_contracts():
    assert historical.PROTOCOL == "quote-authored-commitment-repair-v3.1"
    assert historical.RepairReply is not repair.RepairReply
    assert (
        "declarations"
        in historical.RepairReply.model_json_schema()["$defs"]["Formula"]["properties"]
    )
    assert (
        "declaration_operations"
        not in historical.RepairReply.model_json_schema()["$defs"]["Formula"]["properties"]
    )
