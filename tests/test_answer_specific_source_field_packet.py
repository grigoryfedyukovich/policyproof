"""Packet binding, scope and independent logical controls; no live-score fixtures."""

import copy
import hashlib
import json

import pytest
from jsonschema import Draft202012Validator
from z3 import And, Bool, Implies, Not, Solver, sat

from bench import answer_specific_document_records as REC
from bench import answer_specific_reference_v3 as R
from bench import answer_specific_review as L
from bench import answer_specific_source_field_packet as P

POLICY = (
    "Évidence — all dataset metadata is CC0. Only records with CC0 share_license_status provide "
    "access to CC0 images. Third-party rights remain separate."
)


def prepared(*, issuer="cma", broad=False):
    field = "share_license_status" if issuer == "cma" else "is_public_domain"
    obj = {"id": 456, field: "Copyrighted" if issuer == "cma" else False}
    if issuer == "aic":
        obj["image_id"] = None
    doc = json.dumps({"data": obj}).encode()
    url = (
        "https://openaccess-api.clevelandart.org/api/artworks/456"
        if issuer == "cma"
        else "https://api.artic.edu/api/v1/artworks/456"
    )
    parsed = REC.parse_record(
        {
            "issuer": issuer,
            "object_id": 456,
            "source_url": url,
            "snapshot_sha256": hashlib.sha256(doc).hexdigest(),
        },
        doc,
    )
    assert parsed["status"] == "parsed"
    public = {
        "id": "c-" + "a" * 24,
        "policy_text": POLICY,
        "question": "Are program designation AND all required rights established?"
        if broad
        else "Is this image designated by the program?",
        "scenario": "The supplied record is snapshot data; independent rights are unreported.",
    }
    context = {
        "origin": "source_document",
        "document_id": url,
        "document_sha256": hashlib.sha256(doc).hexdigest(),
        "field_observations": parsed["observations"],
        "citations": [x["citation"] for x in parsed["observations"]],
        "source_authenticity_verified": False,
        "semantic_truth_verified": False,
    }
    public["scenario"] += (
        P.SNAPSHOT_MARKER
        + P.base._bytes({"assessment_basis": "supplied_snapshot", "evidence": context}).decode()
    )
    tr = R.prepare_target_request(public, protocol=R.TARGET_PROTOCOL_V3)
    target = {
        "yes_means": "Program designation and all required rights clearance."
        if broad
        else "Program designation of this exact image.",
        "answer_mode": "eligibility",
        "quantifier": "individual",
        "time": "At the supplied snapshots.",
        "scope": "Full conjunction; preserve independent rights." if broad else "Designation only.",
        "explicit_conditions": [],
        "question_evidence_ids": [
            x["citation_id"] for x in tr["citation_catalog"] if x["source"] == "question"
        ],
        "context_evidence_ids": [
            x["citation_id"] for x in tr["citation_catalog"] if x["source"] == "scenario"
        ],
    }
    req = L._seal(
        {
            "public": public,
            "literal_target": target,
            "citation_catalog": tr["citation_catalog"],
            "prompt": "Judge the full original question independently.",
            "response_schema": {
                "type": "object",
                "properties": {"value": {"enum": ["yes", "no", "undetermined", "unresolved"]}},
                "required": ["value"],
                "additionalProperties": False,
            },
        }
    )
    quote = "Only records with CC0 share_license_status provide access to CC0 images."
    start = POLICY.index(quote)
    spec = {
        "issuer": issuer,
        "document_kind": "artwork_record",
        "public_sha256": L.digest(public),
        "policy_sha256": hashlib.sha256(POLICY.encode()).hexdigest(),
        "literal_target_sha256": L.digest(P.base._meaning(target)),
        "document_sha256": hashlib.sha256(doc).hexdigest(),
        "relationships": [
            {
                "field_paths": [["data", field]],
                "condition_proposition": "The record field denotes CC0 status.",
                "policy_proposition": "CC0 imagery is supplied through the documented API.",
                "policy_scope": "cc0_api_image_access",
                "target_component_scope": "cc0_image_program_designation",
                "relation": "necessary",
                "scope_transfer": "not_established",
                "policy_quotes": [{"start": start, "end": start + len(quote), "quote": quote}],
                "limits": [
                    "API supply is not silently equated with full program designation or other-rights clearance."
                ],
            }
        ],
        "reviewer_id": "offline-packet-review",
        "review_record_id": "review-1",
        "reviewed_at": "2026-11-15T00:00:00Z",
    }
    packet = P.prepare_packet(req, target, parsed, doc, spec)
    return req, target, parsed, doc, spec, packet


@pytest.mark.parametrize("broad", [False, True])
def test_packet_keeps_full_input_schema_and_unknown_rights_without_a_verdict(broad):
    req, target, parsed, doc, spec, packet = prepared(broad=broad)
    before = copy.deepcopy((req, target, parsed, spec))
    new = P.prepare_reference_request(req, packet, target, parsed, doc)
    assert new["public"] == req["public"] and new["literal_target"] == target
    assert new["response_schema"] == req["response_schema"]
    assert new["request_sha256"] != req["request_sha256"]
    assert (
        new["source_field_packet"]["relationship_status"]
        == "proposed_for_independent_source_review"
    )
    assert new["source_field_packet"]["relationships"][0]["scope_transfer"] == "not_established"
    assert "reviewer_id" not in new["source_field_packet"]
    assert (
        not {"answer", "expected_answer", "reference", "candidate", "rights_clearance"}
        & new["source_field_packet"].keys()
    )
    assert (req, target, parsed, spec) == before
    P.verify_packet(packet, req, target, parsed, doc)
    with pytest.raises(ValueError, match="already attached"):
        P.prepare_reference_request(new, packet, target, parsed, doc)


@pytest.mark.parametrize(
    "field", ["public_sha256", "policy_sha256", "literal_target_sha256", "document_sha256"]
)
def test_foreign_snapshot_or_target_hash_cannot_enter_packet(field):
    req, target, parsed, doc, spec, _ = prepared()
    spec[field] = "0" * 64
    with pytest.raises(ValueError):
        P.prepare_packet(req, target, parsed, doc, spec)


@pytest.mark.parametrize(
    "mutation",
    [
        "issuer",
        "document-kind",
        "field",
        "quote",
        "span",
        "scope-transfer",
        "scope",
        "duplicate-field",
        "empty-field",
        "expected-answer",
        "narrow-target",
        "document",
    ],
)
def test_wrong_field_scope_or_source_binding_is_not_repaired(mutation):
    req, target, parsed, doc, spec, _ = prepared(broad=True)
    rule = spec["relationships"][0]
    if mutation == "issuer":
        spec["issuer"] = "aic"
    elif mutation == "document-kind":
        spec["document_kind"] = "image_record"
    elif mutation == "field":
        rule["field_paths"] = [["info", "license_text"]]
    elif mutation == "quote":
        rule["policy_quotes"][0]["quote"] = "An invented rule."
    elif mutation == "span":
        rule["policy_quotes"][0]["start"] += 1
    elif mutation == "scope-transfer":
        rule["scope_transfer"] = "same_scope"
    elif mutation == "scope":
        rule["policy_scope"] = "all_lawfulness"
    elif mutation == "duplicate-field":
        rule["field_paths"] *= 2
    elif mutation == "empty-field":
        rule["field_paths"] = [[]]
    elif mutation == "expected-answer":
        spec["expected_answer"] = "no"
    elif mutation == "narrow-target":
        target["yes_means"] = "Program designation only."
    else:
        doc += b"changed"
    with pytest.raises(ValueError):
        P.prepare_packet(req, target, parsed, doc, spec)


@pytest.mark.parametrize("mutation", ["candidate", "label", "stale-seal"])
def test_source_request_cannot_carry_a_candidate_or_evaluator_label(mutation):
    req, target, parsed, doc, spec, _ = prepared()
    if mutation == "candidate":
        req = L._seal({**req, "frozen_candidate": {"answer": "no"}})
    elif mutation == "label":
        req = L._seal({**req, "expected_answer": "no"})
    else:
        req["prompt"] = "changed after seal"
    with pytest.raises(ValueError):
        P.prepare_packet(req, target, parsed, doc, spec)


def test_resealed_packet_cannot_rewrite_relationship_or_observed_truth():
    req, target, parsed, doc, spec, packet = prepared()
    for mutate in ["relation", "truth"]:
        changed = copy.deepcopy(packet)
        if mutate == "relation":
            changed["model_view"]["relationships"][0]["relation"] = "equivalent"
        else:
            changed["model_view"]["field_observations"][-1]["value"] = "CC0"
        changed["record_sha256"] = L.digest(
            {k: v for k, v in changed.items() if k != "record_sha256"}
        )
        with pytest.raises(ValueError):
            P.verify_packet(changed, req, target, parsed, doc)


def test_a_valid_but_foreign_record_cannot_replace_the_model_visible_snapshot():
    req, target, _, _, spec, _ = prepared()
    doc = json.dumps({"data": {"id": 999, "share_license_status": "CC0"}}).encode()
    parsed = REC.parse_record(
        {
            "issuer": "cma",
            "object_id": 999,
            "source_url": "https://openaccess-api.clevelandart.org/api/artworks/999",
            "snapshot_sha256": hashlib.sha256(doc).hexdigest(),
        },
        doc,
    )
    assert parsed["status"] == "parsed"
    spec["document_sha256"] = hashlib.sha256(doc).hexdigest()
    with pytest.raises(ValueError, match="presented source snapshot"):
        P.prepare_packet(req, target, parsed, doc, spec)


def test_missing_snapshot_or_external_basis_is_not_silently_upgraded():
    for mutation in ["missing", "external"]:
        req, target, parsed, doc, spec, _ = prepared()
        if mutation == "missing":
            req["public"]["scenario"] = "No source snapshot supplied."
        else:
            prefix, _, tail = req["public"]["scenario"].rpartition(P.SNAPSHOT_MARKER)
            payload = json.loads(tail)
            payload["assessment_basis"] = "external_verification"
            req["public"]["scenario"] = prefix + P.SNAPSHOT_MARKER + json.dumps(payload)
        spec["public_sha256"] = L.digest(req["public"])
        req = L._seal({k: v for k, v in req.items() if k != "request_sha256"})
        with pytest.raises(ValueError):
            P.prepare_packet(req, target, parsed, doc, spec)


def test_aic_work_flag_requires_a_reviewed_relation_not_an_automatic_image_verdict():
    req, target, parsed, doc, spec, _ = prepared(issuer="aic")
    spec["relationships"][0].update(
        policy_scope="work_public_domain", relation="no_qualified_relation"
    )
    packet = P.prepare_packet(req, target, parsed, doc, spec)
    assert packet["model_view"]["relationships"][0]["relation"] == "no_qualified_relation"
    assert packet["model_view"]["field_observations"][1]["value"] is False
    assert packet["model_view"]["publication_authority"] == "none"


def test_packet_specification_schema_is_formally_valid():
    Draft202012Validator.check_schema(P.PacketSpecification.model_json_schema())
    req, target, parsed, doc, spec, packet = prepared()
    Draft202012Validator(P.PacketSpecification.model_json_schema()).validate(spec)


def possible(formulas, proposition):
    solver = Solver()
    solver.add(*formulas, proposition)
    return solver.check() == sat


def test_known_false_necessary_program_condition_decides_conjunction_without_clearing_rights():
    program, condition, rights = Bool("program"), Bool("condition"), Bool("rights")
    facts = [Implies(program, condition), Not(condition)]
    assert not possible(facts, And(program, rights))
    assert possible(facts, rights) and possible(facts, Not(rights))


def test_program_true_and_unknown_rights_does_not_decide_full_conjunction():
    program, rights = Bool("program"), Bool("rights")
    facts = [program]
    assert possible(facts, And(program, rights)) and possible(facts, Not(And(program, rights)))


def test_api_availability_rule_without_a_scope_bridge_cannot_negate_designation():
    api, condition, designation = Bool("api"), Bool("condition"), Bool("designation")
    facts = [Implies(api, condition), Not(condition)]
    assert not possible(facts, api)
    assert possible(facts, designation) and possible(facts, Not(designation))


@pytest.mark.parametrize(
    "relation", ["necessary", "sufficient", "equivalent", "no_qualified_relation"]
)
def test_relation_direction_is_not_automatically_strengthened(relation):
    program, condition = Bool("program"), Bool("condition")
    rules = {
        "necessary": [Implies(program, condition)],
        "sufficient": [Implies(condition, program)],
        "equivalent": [program == condition],
        "no_qualified_relation": [],
    }
    facts = rules[relation] + [Not(condition)]
    assert possible(facts, program) == (relation in ["sufficient", "no_qualified_relation"])


def test_metadata_license_and_unexcluded_waiver_cannot_supply_a_negative_image_proof():
    metadata, work_pd, waiver, image = (
        Bool("metadata"),
        Bool("work_pd"),
        Bool("waiver"),
        Bool("image"),
    )
    facts = [metadata, Not(work_pd), image == waiver]
    assert possible(facts, image) and possible(facts, Not(image))
