"""Compare one captured answer to a cited, answer-sensitive alternative."""

import copy
import sys

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_commitment_verification as verification
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_collection as collection
from tests.test_answer_specific_review import PUBLIC, cite, proposal, raw
from tests.test_answer_specific_source_collection import CHILD, freeze, prepare_wave


def parent(answer="yes"):
    request = qa.prepare_prediction(
        {**PUBLIC, "id": "c-" + "1" * 24}, protocol=qa.PREDICTION_PROTOCOL
    )
    request_bytes = io._canonical(request)
    reply = raw(proposal(request, answer=answer))
    return request_bytes, reply, io._capture_receipt(io._digest(request_bytes), reply)


def finding(request):
    policy = next(c for c in request["citation_catalog"] if c["source"] == "policy_text")
    citations = {
        "policy_evidence_ids": [policy["citation_id"]],
        "context_evidence_ids": [cite(request, "question"), cite(request, "scenario")],
    }
    return {
        **citations,
        "decision": "withhold",
        "reason": "The outcome changes with the missing case fact.",
        "counterexample": {
            **citations,
            "kind": "missing_case_fact",
            "question_excerpt": request["public"]["question"],
            "policy_clause": policy["quote"],
            "difference": "Was the library membership suspended?",
            "reason": "Alternative completions must be evaluated explicitly.",
            "branches": [
                {
                    **citations,
                    "condition": "Member is active",
                    "outcome": "yes",
                    "reason": "Allowed.",
                },
                {
                    **citations,
                    "condition": "Member is suspended",
                    "outcome": "no",
                    "reason": "The suspension blocks this route.",
                },
            ],
        },
    }


def test_verification_is_bound_to_the_exact_binary_and_public_case():
    request_bytes, reply, receipt = parent()
    request = verification.prepare_verification(request_bytes, reply, receipt)
    assert request["parent"] == {
        "input_sha256": receipt["request_sha256"],
        "reply_sha256": receipt["raw_sha256"],
    }
    assert request["public"] == qa._strict(request_bytes)["public"]
    assert verification.validate_reply(request, raw(finding(request))).decision == "withhold"
    with pytest.raises(ValueError, match="does not bind"):
        verification.prepare_verification(request_bytes, reply + b"\n", receipt)
    with pytest.raises(ValueError, match="valid first binary"):
        verification.prepare_verification(*parent("abstain"))
    changed = copy.deepcopy(request)
    changed["candidate"]["rationale"] = "rewritten"
    with pytest.raises(ValueError, match="request changed"):
        verification.validate_reply(changed, raw(finding(request)))


@pytest.mark.parametrize(
    "defect",
    ["no_witness", "policy_quote", "question_quote", "same_outcome", "same_condition", "circular"],
)
def test_only_bound_answer_sensitive_counterexamples_are_admitted(defect):
    request = verification.prepare_verification(*parent())
    reply = finding(request)
    example = reply["counterexample"]
    if defect == "no_witness":
        reply["counterexample"] = None
    elif defect == "policy_quote":
        example["policy_clause"] = "invented policy"
    elif defect == "question_quote":
        example["branches"][0]["context_evidence_ids"] = [cite(request, "scenario")]
    elif defect == "same_outcome":
        example["branches"][1]["outcome"] = "yes"
    elif defect == "same_condition":
        example["branches"][1]["condition"] = example["branches"][0]["condition"]
    else:
        example["difference"] = request["candidate"]["yes_means"]
    with pytest.raises(ValueError):
        verification.validate_reply(request, raw(reply))


def test_v2_names_question_handles_and_constrains_only_the_witness_context():
    frozen = parent()
    original = verification.prepare_verification(*frozen)
    assert original == verification.prepare_verification(*frozen, protocol=verification.PROTOCOL)
    request = verification.prepare_verification(*frozen, protocol=verification.PROTOCOL_V2)
    assert request["prompt"].startswith(original["prompt"])
    assert request["public"] == original["public"] and request["parent"] == original["parent"]
    question_ids = [
        row["citation_id"] for row in request["citation_catalog"] if row["source"] == "question"
    ]
    assert question_ids and all(citation in request["prompt"] for citation in question_ids)
    schema = copy.deepcopy(original["response_schema"])
    for name in ("Counterexample", "Branch"):
        schema["$defs"][name]["properties"]["context_evidence_ids"]["contains"] = {
            "enum": question_ids
        }
    assert request["response_schema"] == schema
    Draft202012Validator.check_schema(schema)
    valid = finding(request)
    assert Draft202012Validator(schema).is_valid(valid)
    assert verification.validate_reply(request, raw(valid)).decision == "withhold"
    retain = {
        **valid,
        "decision": "retain",
        "counterexample": None,
        "context_evidence_ids": [cite(request, "scenario")],
    }
    assert Draft202012Validator(schema).is_valid(retain)
    assert verification.validate_reply(request, raw(retain)).decision == "retain"


def test_v3_adds_scope_guidance_without_changing_reply_or_parent_contract():
    frozen = parent()
    prior = verification.prepare_verification(*frozen, protocol=verification.PROTOCOL_V2)
    request = verification.prepare_verification(*frozen, protocol=verification.PROTOCOL_V3)
    assert request["prompt"] == prior["prompt"] + verification.SCOPE_GUIDANCE
    assert {k: v for k, v in request.items() if k not in ("prompt", "protocol", "request_sha256")} == {
        k: v for k, v in prior.items() if k not in ("prompt", "protocol", "request_sha256")
    }
    assert verification.validate_reply(request, raw(finding(request))).decision == "withhold"


@pytest.mark.parametrize("position", ["counterexample", 0, 1])
def test_v2_rejects_a_missing_question_anchor_in_any_witness_context(position):
    request = verification.prepare_verification(*parent(), protocol=verification.PROTOCOL_V2)
    reply = finding(request)
    witness = reply["counterexample"]
    target = witness if position == "counterexample" else witness["branches"][position]
    target["context_evidence_ids"] = [cite(request, "scenario")]
    assert not Draft202012Validator(request["response_schema"]).is_valid(reply)
    with pytest.raises(ValueError, match="must cite the quoted question wording"):
        verification.validate_reply(request, raw(reply))


def test_v2_a_question_handle_still_has_to_contain_the_exact_quoted_excerpt():
    request = verification.prepare_verification(*parent(), protocol=verification.PROTOCOL_V2)
    reply = finding(request)
    reply["counterexample"]["question_excerpt"] = "Can I get a membership?"
    assert Draft202012Validator(request["response_schema"]).is_valid(reply)
    with pytest.raises(ValueError, match="must cite the quoted question wording"):
        verification.validate_reply(request, raw(reply))


@pytest.mark.parametrize("mutation", ["protocol", "constraint"])
def test_v2_verifier_request_must_match_the_exact_protocol_contract(mutation):
    request = verification.prepare_verification(*parent(), protocol=verification.PROTOCOL_V2)
    changed = copy.deepcopy(request)
    if mutation == "protocol":
        changed["protocol"] = verification.PROTOCOL
    else:
        del changed["response_schema"]["$defs"]["Branch"]["properties"]["context_evidence_ids"][
            "contains"
        ]
    changed.pop("request_sha256")
    with pytest.raises(ValueError, match="request changed"):
        verification.verify_request(qa.legacy._seal(changed))


@pytest.mark.parametrize(
    ("protocol", "decision", "omit_anchor"),
    [
        (verification.PROTOCOL, "retain", False),
        (verification.PROTOCOL_V2, "withhold", False),
        (verification.PROTOCOL_V2, "withhold", True),
    ],
)
def test_registered_verification_collects_one_reply_and_replays_it(
    tmp_path, protocol, decision, omit_anchor
):
    root, reg, log = prepare_wave(tmp_path, {})
    job = reg["jobs"][0]
    slot = root / "jobs" / job["job"]
    request = verification.prepare_verification(*parent(), protocol=protocol)
    body = finding(request)
    if decision == "retain":
        body.update(decision=decision, counterexample=None)
    if omit_anchor:
        body["counterexample"]["branches"][1]["context_evidence_ids"] = [cite(request, "scenario")]
    request_bytes = io._canonical(request)
    payload = b"Verification\n" + request_bytes
    (slot / "request.json").write_bytes(request_bytes)
    (slot / "stdin.txt").write_bytes(payload)
    job.update(request_sha256=io._digest(request_bytes), stdin_sha256=io._digest(payload))
    reg["protocol"] = collection.VERIFICATION_PROTOCOL
    reg["argv"] = [
        sys.executable,
        "-c",
        CHILD,
        io._canonical({request["public"]["id"]: body}).decode(),
        str(log),
    ]
    digest = freeze(root, reg)
    with pytest.raises(ValueError, match="wrong review protocol"):
        collection.resume_source_collection(root, registration_sha256=digest)
    result = collection.resume_verification_collection(root, registration_sha256=digest)
    assert result["complete"]
    status = "failure" if omit_anchor else "completed"
    assert result["slots"][slot.name]["status"] == status
    terminal = qa._strict((slot / "terminal.json").read_bytes())
    if omit_anchor:
        assert terminal["error"] == "recovered response violates the frozen schema"
    else:
        assert terminal["answer"] == decision
    response = slot / "response.json"
    captured = response.read_bytes()
    assert qa._strict(captured) == body
    io.verify_capture_receipt(
        terminal["receipt"], request_bytes=request_bytes, reply_bytes=captured
    )
    assert collection.resume_verification_collection(root, registration_sha256=digest) == result
    response.write_bytes(captured + b"\n")
    with pytest.raises(ValueError, match="does not bind"):
        collection.resume_verification_collection(root, registration_sha256=digest)
    assert len(log.read_text().splitlines()) == 1
