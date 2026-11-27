import json

import pytest

from bench import portfolio_sol_qualification as sol
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes


def registration(
    tmp_path,
    monkeypatch,
    *,
    cases=None,
    session_cap=40,
    token_stop=1_000_000,
    recovery_cap=0,
    handoff_policy="exact",
):
    cases = cases or {"q-aa": {"url": "source", "question": "May I apply?", "scenario": "I am 18."}}
    policies = {
        case["url"]: "You can apply if you are at least 18."
        + (f" Published under {case['url']}." if case["url"] != "source" else "")
        for case in cases.values()
    }
    pins = {"dataset": "pinned"}
    monkeypatch.setattr(sol, "load_corpus", lambda _: (cases, policies, {}, pins))
    prompts, members = sol.batches("integrated", "direct", cases, policies)
    original = tmp_path / "original" / "registration.json"
    seal(
        original,
        {
            "model": "gpt-6.2-sol",
            "cases": cases,
            "archive_sha256": pins,
            "source_hashes": {url: digest(text.encode()) for url, text in policies.items()},
            "compact": {
                key: {"sha256": digest(raw), "cases": members[key]} for key, raw in prompts.items()
            },
            "qualification_cap": 1_000_000,
            "parameters": {"refinement_cap": 1, "augment_cap": 48, "recovery_cap": recovery_cap},
        },
    )
    for key, raw in prompts.items():
        seal_bytes(original.parent / "compact-requests" / f"{key}.txt", raw)
    out = tmp_path / "run"
    sol.initialize(
        out,
        original,
        session_cap=session_cap,
        observed_token_stop=token_stop,
        handoff_policy=handoff_policy,
    )
    return out


def write_journal(root, key, tmp_path, reply, *, changed_part=False, usage=True, handoff="exact"):
    path = root / "jobs" / key
    attempt = read(path / "attempt.json")
    parts = [x.read_text() for x in sorted(path.glob("part-*.txt"))]
    if changed_part:
        parts[0] += "!"
    fixture = []

    def add(kind, payload):
        fixture.append({"type": kind, "payload": payload})

    add(
        "session_meta",
        {
            "id": key,
            "source": {
                "subagent": {
                    "thread_spawn": {
                        field: attempt[field] for field in ("parent_thread_id", "agent_path")
                    }
                }
            },
        },
    )
    add("turn_context", {"model": "gpt-6.2-sol", "effort": "low"})
    spec = read(path / "handoff.json")
    recipient = attempt["agent_path"]
    body = (
        {"type": "encrypted_content", "encrypted_content": "opaque"}
        if handoff == "opaque"
        else {
            "type": "input_text",
            "text": spec["message"] + (" Extra instruction." if handoff == "changed" else ""),
        }
    )
    add(
        "response_item",
        {
            "type": "agent_message",
            "author": "/root",
            "recipient": recipient,
            "content": [
                {
                    "type": "input_text",
                    "text": f"Message Type: NEW_TASK\nTask name: {recipient}\nSender: /root\nPayload:\n",
                },
                body,
            ],
        },
    )
    for part in parts:
        add("response_item", {"type": "custom_tool_call"})
        add(
            "response_item",
            {
                "type": "custom_tool_call_output",
                "output": [
                    {"type": "input_text", "text": "Script completed"},
                    {"type": "input_text", "text": part},
                ],
            },
        )
    add(
        "response_item",
        {
            "role": "assistant",
            "phase": "final_answer",
            "content": [{"text": reply.decode()}],
        },
    )
    if usage:
        add(
            "event_msg",
            {
                "type": "token_count",
                "info": {
                    "total_token_usage": {
                        "input_tokens": 100,
                        "cached_input_tokens": 80,
                        "output_tokens": 20,
                        "total_tokens": 120,
                    }
                },
            },
        )
    add("event_msg", {"type": "task_complete"})
    journal = tmp_path / f"{key}.jsonl"
    journal.write_bytes(b"\n".join(canonical(row) for row in fixture))
    return journal


def test_utf8_chunks_reconstruct_byte_for_byte_and_batch_deduplicates_documents():
    raw = ("x" * (sol._CHUNK_BYTES - 1) + "€" + "z" * 18_000).encode()
    pieces = list(sol._chunks(raw))
    assert b"".join(pieces) == raw
    assert all(piece.decode() and len(piece) <= sol._CHUNK_BYTES for piece in pieces)

    def wire(payload):
        return b"Follow the rule." + sol._SCHEMA + b"{}" + sol._INPUT + canonical(payload)

    first = wire({"policy": "shared policy", "approved_rules": [{"id": "r"}], "scenario": "a"})
    second = wire({"policy": "shared policy", "approved_rules": [{"id": "r"}], "scenario": "b"})
    phase, logical, batched = next(sol._requests({"one": first, "two": second}))
    data = json.loads(batched.split(sol._INPUT, 1)[1])
    assert logical == {"one": digest(first), "two": digest(second)} and phase == "rows"
    assert len(data["documents"]) == len(data["rule_sets"]) == 1
    assert {row["scenario"] for row in data["rows"].values()} == {"a", "b"}


def test_capture_rejects_changed_input_and_forbids_duplicate_handoff(tmp_path, monkeypatch):
    root = registration(tmp_path, monkeypatch, session_cap=1)
    first = sol.advance(root, tmp_path)
    (key,) = first["waiting"]
    assert first["phase"] == "source-reference"
    spec = sol.reserve(root, key, "test-parent")
    assert spec["model"] == "gpt-6.2-sol" and spec["fork_turns"] == "none"
    with pytest.raises(ValueError, match="already claimed"):
        sol.reserve(root, key, "test-parent")
    journal = write_journal(root, key, tmp_path, b'{"results":{}}', changed_part=True)
    receipt = sol.collect(root, key, journal)
    assert not receipt["verified_input"]
    assert receipt == sol.collect(root, key, journal)
    assert not (root / "candidate.json").exists()
    (next_key,) = sol.advance(root, tmp_path)["waiting"]
    with pytest.raises(ValueError, match="dispatch stop"):
        sol.reserve(root, next_key, "test-parent")


@pytest.mark.parametrize(
    ("token_stop", "usage", "reason"),
    [
        (120, True, "dispatch stop"),
        (1000, False, "finish capture"),
    ],
)
def test_dispatch_checks_meter_between_sessions(tmp_path, monkeypatch, token_stop, usage, reason):
    root = registration(tmp_path, monkeypatch, token_stop=token_stop)
    (first,) = sol.advance(root, tmp_path)["waiting"]
    sol.reserve(root, first, "parent")
    sol.collect(root, first, write_journal(root, first, tmp_path, b'{"results":{}}', usage=usage))
    (second,) = sol.advance(root, tmp_path)["waiting"]
    with pytest.raises(ValueError, match=reason):
        sol.reserve(root, second, "parent")


def test_run_case_through_all_sol_stages_and_resume(tmp_path, monkeypatch):
    root = registration(tmp_path, monkeypatch)
    quote = "You can apply if you are at least 18."
    ref = {"answer": "yes", "rationale": "Age is established.", "policy_quote": quote}
    review = {"approved": ["age"], "rationale": "The rule and fact match."}
    answers = {
        "source-reference": ref,
        "interpret": {
            "rules": [
                {
                    "id": "age",
                    "direction": "sufficient",
                    "outcome": "eligible to apply",
                    "conclusion": "Those at least 18 can apply.",
                    "quote": quote,
                    "predicates": [
                        {
                            "id": "age",
                            "meaning": "at least 18",
                            "quote": quote,
                            "role": "requirement",
                        }
                    ],
                }
            ]
        },
        "policy-review": review,
        "initial-bind": {
            "target": "individual_eligibility",
            "proposition": "Applicant can apply.",
            "gap": "none",
            "bindings": [
                {
                    "rule_id": "age",
                    "relation": "exact",
                    "findings": {
                        "age": {
                            "status": "met",
                            "fact": {"field": "scenario", "quote": "I am 18."},
                        },
                    },
                }
            ],
        },
        "initial-case-review": review,
    }
    expected_phases = [
        "source-reference",
        "compact",
        "interpret",
        "policy-review",
        "initial-bind",
        "initial-case-review",
        "paired-assessment",
        "second-paired-assessment",
    ]
    for name in expected_phases:
        state = sol.advance(root, tmp_path)
        assert state["phase"] == name
        (key,) = state["waiting"]
        assert sol.advance(root, tmp_path)["waiting"] == [key]
        sol.reserve(root, key, "parent")
        job = sol._jobs(root)[key]
        prompt = b"".join(p.read_bytes() for p in sorted((root / "jobs" / key).glob("part-*.txt")))
        if name == "source-reference":
            assert not (root / "references.json").exists()
            assert b"scenario" in prompt and b"blind_source_reference" not in prompt
        elif name == "compact":
            assert (root / "references.json").is_file()
        if name == "compact":
            response = {
                "results": {
                    "q-aa": {
                        "answer": "abstain",
                        "rationale": "Insufficient information.",
                        "gap": "age?",
                        "evidence": None,
                    }
                }
            }
        else:
            row = answers.get(
                name,
                {
                    "first": {
                        "answer": "unresolved",
                        "binary": "none",
                        "partial_information": "none",
                        "rationale": "First withheld.",
                    },
                    "second": {
                        "answer": "supported",
                        "binary": "supported_yes",
                        "partial_information": "none",
                        "rationale": "Second checked.",
                    },
                },
            )
            response = {"results": dict.fromkeys(job["logical_requests"], row)}
        receipt = sol.collect(root, key, write_journal(root, key, tmp_path, canonical(response)))
        assert receipt["verified_input"] and receipt["collected_rows"] == 1
    assert sol.advance(root, tmp_path)["complete"]
    assert sol.advance(root, tmp_path)["complete"]
    result = read(root / "qualification.json")
    assert result["candidate"]["by_case"]["q-aa"]["final"]["answer"] == "yes"
    assert result["assessments"]["q-aa"]["final"] == "supported"
    assert not result["launch_gate"]["checks"]["qualification_budget"]
    assert not result["launch_gate"]["passed"]


def test_48_case_rehearsal_batches_every_phase_without_losing_cases(tmp_path, monkeypatch):
    cases = {
        f"q-{idx:02x}": {
            "url": f"source-{idx % 13}",
            "question": f"Can applicant {idx} apply?",
            "scenario": "I am 18.",
        }
        for idx in range(48)
    }
    root = registration(tmp_path, monkeypatch, cases=cases, session_cap=50)
    quote = "You can apply if you are at least 18."
    review = {"approved": ["age"], "rationale": "Fixture evaluator approved the rule."}
    assessed = {
        "answer": "supported",
        "binary": "supported_yes",
        "partial_information": "none",
        "rationale": "Fixture source review.",
    }
    abstention = {
        "answer": "unresolved",
        "binary": "none",
        "partial_information": "none",
        "rationale": "The answer was withheld.",
    }
    responses = {
        "source-reference": {
            "answer": "yes",
            "rationale": "The given age meets the rule.",
            "policy_quote": quote,
        },
        "interpret": {
            "rules": [
                {
                    "id": "age",
                    "direction": "sufficient",
                    "outcome": "eligible to apply",
                    "conclusion": "Adults can apply.",
                    "quote": quote,
                    "predicates": [
                        {
                            "id": "age",
                            "meaning": "age at least 18",
                            "quote": quote,
                            "role": "requirement",
                        }
                    ],
                }
            ]
        },
        "policy-review": review,
        "initial-bind": {
            "target": "individual_eligibility",
            "proposition": "Applicant can apply.",
            "gap": "none",
            "bindings": [
                {
                    "rule_id": "age",
                    "relation": "exact",
                    "findings": {
                        "age": {
                            "status": "met",
                            "fact": {"field": "scenario", "quote": "I am 18."},
                        },
                    },
                }
            ],
        },
        "initial-case-review": review,
    }
    logical_counts = {}
    while (state := sol.advance(root, tmp_path)).get("complete") is not True:
        phase = state["phase"]
        logical_counts[phase] = 0
        for key in state["waiting"]:
            sol.reserve(root, key, "parent")
            job = sol._jobs(root)[key]
            prompt = b"".join(
                p.read_bytes() for p in sorted((root / "jobs" / key).glob("part-*.txt"))
            )
            if phase == "compact":
                inputs = json.loads(prompt.split(b"\n\nINPUT:\n", 1)[1])
                keys = inputs["cases"]
                logical_counts[phase] += len(keys)
                results = dict.fromkeys(
                    keys,
                    {
                        "answer": "abstain",
                        "gap": "age?",
                        "rationale": "Fixture compact answer.",
                        "evidence": None,
                    },
                )
            else:
                keys = job["logical_requests"]
                logical_counts[phase] += len(keys)
                results = {}
                for logical in keys:
                    if phase in responses:
                        results[logical] = responses[phase]
                    else:
                        alias = logical[:4]
                        assert alias in cases
                        reverse = int(alias[-1], 16) % 2 == 1
                        results[logical] = {
                            "first": assessed if reverse else abstention,
                            "second": abstention if reverse else assessed,
                        }
            journal = write_journal(root, key, tmp_path, canonical({"results": results}))
            assert sol.collect(root, key, journal)["verified_input"]

    result = read(root / "qualification.json")
    assert set(result["candidate"]["by_case"]) == set(result["assessments"]) == set(cases)
    assert result["launch_gate"]["assessed"] == 48
    assert result["launch_gate"]["checks"]["reuse"]
    assert result["launch_gate"]["checks"]["useful_improvement"]
    assert not result["launch_gate"]["passed"]
    assert logical_counts == {
        "source-reference": 48,
        "compact": 48,
        "interpret": 13,
        "policy-review": 13,
        "initial-bind": 48,
        "initial-case-review": 48,
        "paired-assessment": 48,
        "second-paired-assessment": 48,
    }


@pytest.mark.parametrize(("handoff", "expected"), [("changed", "mismatch"), ("opaque", "opaque")])
def test_changed_or_opaque_handoff_is_quarantined(tmp_path, monkeypatch, handoff, expected):
    root = registration(tmp_path, monkeypatch)
    (key,) = sol.advance(root, tmp_path)["waiting"]
    spec = sol.reserve(root, key, "parent")
    sol.verify_handoff(root, key, spec)
    with pytest.raises(ValueError, match="differ"):
        sol.verify_handoff(
            root, key, spec | {"message": spec["message"] + " Additional direction."}
        )
    raw = b'{"results":{"q-aa-source-reference":{"answer":"unresolved"}}}'
    receipt = sol.collect(root, key, write_journal(root, key, tmp_path, raw, handoff=handoff))
    assert receipt["verified_input"] and receipt["handoff"] == expected
    assert receipt["collected_rows"] == 0
    (following,) = sol.advance(root, tmp_path)["waiting"]
    with pytest.raises(ValueError, match="not independently verified"):
        sol.reserve(root, following, "parent")


@pytest.mark.parametrize(
    ("handoff", "changed_part", "accepted"),
    [("opaque", False, True), ("opaque", True, False), ("changed", False, False)],
)
def test_prospective_observed_policy_requires_matching_delivered_bytes(
    tmp_path, monkeypatch, handoff, changed_part, accepted
):
    root = registration(tmp_path, monkeypatch, handoff_policy="observed")
    (key,) = sol.advance(root, tmp_path)["waiting"]
    spec = sol.reserve(root, key, "parent")
    sol.verify_handoff(root, key, spec)
    raw = canonical(
        {
            "results": {
                "q-aa-source-reference": {
                    "answer": "unresolved",
                    "rationale": "The source leaves the target open.",
                    "policy_quote": None,
                }
            }
        }
    )
    receipt = sol.collect(
        root,
        key,
        write_journal(root, key, tmp_path, raw, handoff=handoff, changed_part=changed_part),
    )
    state = sol.advance(root, tmp_path)
    assert not receipt["independently_verified_launch_text"]
    assert receipt["collected_rows"] == int(accepted)
    assert state["opaque_handoffs"] == ([key] if handoff == "opaque" else [])
    (following,) = state["waiting"]
    if accepted:
        assert read(root / "references.json")["q-aa"]["answer"] == "unresolved"
        sol.reserve(root, following, "parent")
    else:
        with pytest.raises(ValueError, match="not independently verified"):
            sol.reserve(root, following, "parent")


def test_pending_compact_stops_before_recovery_and_actual_failure_has_opaque_id(
    tmp_path, monkeypatch
):
    root = registration(tmp_path, monkeypatch, recovery_cap=1)

    def complete(state, results):
        (key,) = state["waiting"]
        sol.reserve(root, key, "parent")
        sol.collect(root, key, write_journal(root, key, tmp_path, canonical(results)))

    complete(sol.advance(root, tmp_path), {"results": {}})
    compact = sol.advance(root, tmp_path)
    assert compact["phase"] == "compact"
    assert {p.name for p in (root / "phases").iterdir()} == {
        "00-source-reference.json",
        "01-compact.json",
    }
    complete(compact, {"results": {}})
    recovery = sol.advance(root, tmp_path)
    assert recovery["phase"] == "failure-recovery"
    (key,) = recovery["waiting"]
    prompt = (root / "jobs" / key / "part-00.txt").read_bytes()
    request = json.loads(prompt.split(b"\n\n", 1)[1])
    assert request["public"]["id"].startswith("c-")
