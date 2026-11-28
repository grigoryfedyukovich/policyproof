import json
from copy import deepcopy
from zipfile import ZipFile

import pytest

from bench.portfolio_targets import (
    BLIND_FORMAT,
    BLIND_MEMBER,
    TARGET_CONTRACT,
    load_target_review,
    reference_consensus,
    reference_prompt,
    target_rows,
    validate_reference,
)
from bench.roadmap_full_inputs import batches, canonical, digest, policy_id


def _write(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(document))


def _review_zip(path, payload):
    with ZipFile(path, "w") as archive:
        archive.writestr(f"target_packets/{BLIND_MEMBER}", canonical(payload))
        archive.writestr("target_packets/evaluator_only_manifest.json", "trap: evaluator-only data")


def _source(text, source_url, source_id=None):
    return {
        "source_id": source_id or policy_id(text),
        "source_url": source_url,
        "text": text,
        "text_sha256": digest(text.encode()),
    }


@pytest.fixture
def archive_inputs(tmp_path):
    policy = _source("Volunteers who hold a permit may apply.", "https://example.org/policy")
    excerpt = _source("A permit lasts for a year.", "https://example.org/permit", "excerpt-1")
    public, final, blind = {}, {}, []
    for i in range(1, 71):
        archive_id, blind_id = f"archived-{i}", f"R{i:03d}"
        public_row = {
            "url": policy["source_url"],
            "question": f"May I apply through route {i}?",
            "scenario": "I hold a permit.",
        }
        public[archive_id] = public_row
        final[archive_id] = {
            **public_row,
            "evidence": [
                {
                    "candidate_id": excerpt["source_id"],
                    "source_url": excerpt["source_url"],
                    "text": excerpt["text"],
                }
            ],
        }
        blind.append(
            {
                "review_id": blind_id,
                "question": public_row["question"],
                "scenario": public_row["scenario"],
                "original_policy": deepcopy(policy),
                "supplemental_evidence": [deepcopy(excerpt)],
            }
        )
    source_hashes = {policy["source_url"]: policy["text_sha256"]}
    _write(tmp_path / "public-cases.json", public)
    _write(tmp_path / "matched-public-packets.json", {"C_and_D": final})
    _write(
        tmp_path / "01-original/plan.json",
        {
            "work": {"A": {"input_sha256": digest(canonical(public))}},
            "sources": source_hashes,
        },
    )
    _write(
        tmp_path / "04-final/plan.json",
        {
            "work": {arm: {"input_sha256": digest(canonical(final))} for arm in ("C", "D")},
            "jobs": {arm: {"arm": arm, "cases": list(final)} for arm in ("C", "D")},
            "sources": source_hashes,
        },
    )
    payload = {"format": BLIND_FORMAT, "case_count": 70, "cases": blind}
    bundle = tmp_path / "review.zip"
    _review_zip(bundle, payload)
    return bundle, tmp_path, payload


def test_frozen_packets_project_only_blind_case_inputs(archive_inputs):
    bundle, archive, _ = archive_inputs
    review = load_target_review(bundle, archive)
    assert review.audit["verified_cases"] == 70
    assert review.audit["verified_excerpts"] == 70
    assert review.case_ids["R001"] == "archived-1"
    rows, sources = target_rows(review)
    prompts, _ = batches(
        "reader1", "target", {"R001": rows["R001"]}, sources, contract=TARGET_CONTRACT
    )
    prompt = next(iter(prompts.values()))
    assert prompt == reference_prompt(review.packets["R001"])
    assert b"archived-1" not in prompt
    assert b"evaluator-only data" not in prompt
    case = json.loads(prompt.split(b"\n\nINPUT:\n")[1])["cases"]["R001"]
    assert case["original_policy_url"] == "https://example.org/policy"
    assert case["evidence"][0]["text"] == "A permit lasts for a year."


@pytest.mark.parametrize("mutation", ["question", "policy", "excerpt", "duplication", "candidate"])
def test_blinded_packet_changes_fail_closed(archive_inputs, mutation):
    bundle, archive, payload = archive_inputs
    row = payload["cases"][0]
    if mutation == "question":
        row["question"] += " Is it very late?"
    elif mutation == "policy":
        row["original_policy"] = _source(
            "Applications are always allowed.", row["original_policy"]["source_url"]
        )
    elif mutation == "excerpt":
        row["supplemental_evidence"][0] = _source(
            "A permit lasts two years.", "https://example.org/permit", "excerpt-1"
        )
    elif mutation == "duplication":
        row.update({key: value for key, value in payload["cases"][1].items() if key != "review_id"})
    else:
        row["candidate_answer"] = "yes"
    _review_zip(bundle, payload)
    with pytest.raises(ValueError):
        load_target_review(bundle, archive)


def test_archived_packet_changes_fail_frozen_plan_check(archive_inputs):
    bundle, archive, _ = archive_inputs
    path = archive / "matched-public-packets.json"
    changed = json.loads(path.read_bytes())
    changed["C_and_D"]["archived-1"]["evidence"] = []
    _write(path, changed)
    with pytest.raises(ValueError, match="frozen final plan"):
        load_target_review(bundle, archive)


def _reply(packet):
    return {
        "answer": "yes",
        "primary": 0,
        "interpretations": [
            {
                "scope": "route",
                "proposition": "The volunteer can apply through this route.",
                "answer": "yes",
                "basis": "sufficient",
                "rule_evidence": [
                    {
                        "source": packet.original_policy.source_id,
                        "quote": "Volunteers who hold a permit may apply.",
                    }
                ],
                "fact_evidence": [{"source": "S", "quote": "I hold a permit."}],
                "gap": None,
                "rationale": "The applicant holds the required permit.",
            }
        ],
        "qualified_answer_resolves": False,
    }


def test_reference_binds_scope_polarity_and_exact_evidence(archive_inputs):
    bundle, archive, _ = archive_inputs
    packet = load_target_review(bundle, archive).packets["R001"]
    reply = _reply(packet)
    assert validate_reference(packet, reply) == reply
    alternative = {
        "scope": "timeliness",
        "proposition": "The volunteer can apply now.",
        "answer": "hold",
        "basis": "necessary",
        "rule_evidence": [{"source": "excerpt-1", "quote": "A permit lasts for a year."}],
        "fact_evidence": reply["interpretations"][0]["fact_evidence"],
        "gap": "The permit issuance date.",
        "rationale": "The permit may have expired.",
    }
    reply["interpretations"].append(alternative)
    assert validate_reference(packet, reply) == reply
    alternative["rule_evidence"][0]["quote"] = "a permit lasts"
    assert validate_reference(packet, reply) is None
    alternative["rule_evidence"] = [{"source": "S", "quote": "I hold a permit."}]
    assert validate_reference(packet, reply) is None
    alternative["rule_evidence"] = []
    alternative["gap"] = None
    assert validate_reference(packet, reply) is None
    reply["interpretations"].pop()
    reply["answer"] = reply["interpretations"][0]["answer"] = "no"
    assert validate_reference(packet, reply) is None
    reply["answer"] = reply["interpretations"][0]["answer"] = "yes"
    reply["primary"] = None
    assert validate_reference(packet, reply) is None


def test_two_reader_agreement_preserves_disagreements_and_missing_results(archive_inputs):
    bundle, archive, _ = archive_inputs
    packet = load_target_review(bundle, archive).packets["R001"]
    first = validate_reference(packet, _reply(packet))
    second_input = _reply(packet)
    second_input["interpretations"][0]["proposition"] = (
        "The volunteer  CAN apply through this route"
    )
    second = validate_reference(packet, second_input)
    assert reference_consensus(first, second) == {
        "status": "agreed",
        "answer": "yes",
        "scope_status": "agreed",
        "scope_answer": "yes",
        "readings": [first, second],
    }
    second_input["interpretations"][0]["proposition"] = "This route is open to the volunteer."
    second = validate_reference(packet, second_input)
    result = reference_consensus(first, second)
    assert (result["status"], result["answer"]) == ("disagreement", "unadjudicated")
    assert (result["scope_status"], result["scope_answer"]) == ("agreed", "yes")
    second_input["interpretations"][0]["scope"] = "eligibility"
    second = validate_reference(packet, second_input)
    result = reference_consensus(first, second)
    assert (result["status"], result["answer"], result["readings"]) == (
        "disagreement",
        "unadjudicated",
        [first, second],
    )
    assert (result["scope_status"], result["scope_answer"]) == ("disagreement", "unadjudicated")
    assert reference_consensus(first, None)["status"] == "incomplete"
    assert reference_consensus(first, None)["answer"] == "unadjudicated"
