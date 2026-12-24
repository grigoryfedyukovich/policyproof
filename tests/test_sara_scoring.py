import base64
from fractions import Fraction
from importlib.metadata import version
from pathlib import Path

import pytest

from bench.statutory_reasoning import sara_holdout as holdout
from bench.statutory_reasoning import sara_scoring as scoring


def test_decisions_preserve_unresolved_reference_and_nonterminal_statuses():
    custody = {
        "slot-a": {
            "official_id": "q-a",
            "label": "entailment",
            "section": "s1",
            "strata": "exception",
        },
        "slot-b": {
            "official_id": "q-b",
            "label": "contradiction",
            "section": "s2",
            "strata": "numeric_threshold",
        },
    }
    reference = {
        "q-a": {
            "label": "entailment",
            "reference_entails": True,
            "result": {"status": "passed"},
            "discrepancy": False,
        },
        "q-b": {
            "label": "contradiction",
            "reference_entails": False,
            "result": {"status": "timeout"},
            "discrepancy": True,
        },
    }
    receipts = {
        role: {
            "cases": {
                "slot-a": {
                    "status": "answered",
                    "prediction": "entailment",
                    "verification": {"finding": "valid"},
                },
                "slot-b": {"status": "timeout"},
            }
        }
        for role in scoring.ROLES
    }
    rows = scoring.decisions(custody, reference, receipts)
    assert rows[0]["reference_agrees"] is True
    assert rows[0]["arms"]["extract"]["outcome"] == "correct"
    assert rows[1]["reference_agrees"] is False
    assert rows[1]["arms"]["direct"]["outcome"] == "timeout"
    assert scoring.aggregate(rows)["cases"] == 2
    assert scoring.aggregate(rows)["arms"]["direct"]["other"] == {"timeout": 1}


def test_favorable_requires_strict_compatible_currency_saving_when_accuracy_ties():
    tally = {"arms": {"direct": {"correct": 5, "wrong": 2}, "extract": {"correct": 5, "wrong": 2}}}
    costs = {
        "direct": {"billed": {"currency": "USD", "amount_micros": 100}},
        "formal": {"billed": {"currency": "USD", "amount_micros": 80}},
    }
    assert scoring.favorable(tally, costs, Fraction(1, 5))
    costs["formal"]["billed"]["amount_micros"] = 81
    assert not scoring.favorable(tally, costs, Fraction(1, 5))
    costs["formal"]["billed"] = {"currency": "EUR", "amount_micros": 1}
    assert not scoring.favorable(tally, costs, Fraction(1, 5))
    costs["formal"]["billed"] = None
    assert not scoring.favorable(tally, costs, Fraction(1, 5))


def test_favorable_accuracy_gain_does_not_depend_on_cost_ledger():
    tally = {"arms": {"direct": {"correct": 2, "wrong": 2}, "extract": {"correct": 3, "wrong": 2}}}
    assert scoring.favorable(
        tally, {"direct": {"billed": None}, "formal": {"billed": None}}, Fraction(1, 5)
    )


def test_author_ids_reject_duplicate_authors_across_rows():
    with pytest.raises(ValueError, match="distinct isolated author"):
        scoring.author_ids([{"attempt": {"author": "same"}}, {"attempt": {"author": "same"}}])


def terminal(author, status="completed"):
    return {
        "status": status,
        "author": author,
        "observed_model": holdout.SETTINGS["model"],
        "observed_reasoning": holdout.SETTINGS["reasoning"],
        "elapsed_ms": 20,
        "input_tokens": 21 if status == "completed" else None,
        "output_tokens": 5 if status == "completed" else None,
    }


def read(path):
    return holdout.read_json(path.read_bytes())


def synthetic_trial(directory):
    cohort = directory / "cohort"
    operator = cohort / "operator"
    operator.mkdir(parents=True)
    packet_dir = cohort / "policy-packets"
    packet_dir.mkdir()
    policy_inbox = directory / "policy-inbox"
    policy_inbox.mkdir()
    policies = {}
    policy_attempts = {}
    for section in ("1", "2", "3"):
        policy = holdout.policy_id(section)
        statute = f"section{section}"
        packet = {
            "module_id": policy,
            "statutes": {statute: "P implies Q."},
            "source_context": {"sections": [section], "unavailable_text_references": []},
        }
        policies[policy] = holdout.write(packet_dir / f"{policy}.json", packet)
        author = f"policy-{section}"
        policy_attempts[policy] = terminal(author, "timeout" if section == "3" else "completed")
        if section == "3":
            continue
        module = {
            "module_id": policy,
            "source_document_ids": [statute],
            "declarations": [
                {"symbol_id": key, "name": key, "description": key, "sort": {"kind": "Bool"}}
                for key in ("p", "q")
            ],
            "rules": [
                {
                    "rule_id": "rule",
                    "name": "Test policy",
                    "assertion": {
                        "op": "implies",
                        "antecedent": {"op": "ref", "symbol_id": "p"},
                        "consequent": {"op": "ref", "symbol_id": "q"},
                    },
                    "provenance": [{"span_id": statute, "start": 0, "end": 12}],
                }
            ],
        }
        holdout.write(
            policy_inbox / f"{policy}.json",
            {
                "author": author,
                "packet_sha256": policies[policy],
                "status": "translated",
                "module": module,
            },
        )
    cases, custody, reference = {}, {}, {}
    for index, section in enumerate(("1", "2", "3", "1", "2", "3"), 1):
        slot = f"case-{index:03d}"
        official_id = f"fixture_{index}"
        positive = index in (1, 2, 6)
        label = "entailment" if positive else "contradiction"
        cases[slot] = {
            "case_id": slot,
            "primary_section": section,
            "policy_id": holdout.policy_id(section),
            "scenario": f"Independent fixture facts {index}.",
            "question": "Does Q follow?",
        }
        custody[slot] = {
            "official_id": official_id,
            "label": label,
            "section": section,
            "strata": {flag: flag == "exception" for flag in scoring.STRATA},
        }
        reference[official_id] = {
            "label": label,
            "reference_entails": positive,
            "discrepancy": False,
            "result": {"status": "passed"},
        }
    custody_path = operator / "custody.json"
    custody_data = {
        "protocol": holdout.PROTOCOL,
        "archive_sha256": holdout.RELEASE_SHA256,
        "cases": custody,
    }
    # The manifest binds custody bytes before the file becomes available for scoring.
    selection_sha = holdout.digest(b"synthetic selection")
    manifest = {
        "protocol": holdout.PROTOCOL,
        "archive": {"sha256": holdout.RELEASE_SHA256},
        "engine": {
            "runner_sha256": holdout.digest(Path(holdout.__file__).read_bytes()),
            "policyproof": version("policyproof"),
            "z3": version("z3-solver"),
        },
        "policy_packet_sha256": policies,
        "operator_sha256": {
            "cases": holdout.write(operator / "cases.json", cases),
            "custody": holdout.digest(holdout.json_bytes(custody_data)),
            "selection": selection_sha,
        },
        "summary": {"selected": len(cases), "study_scope": "comparison"},
        "settings": holdout.SETTINGS,
        "prompts_and_schemas": holdout.methods(),
        "protocol_rules": holdout.comparison_protocol(),
    }
    manifest_sha = holdout.write(cohort / "manifest.json", manifest)
    policy_ledger = directory / "policy-attempts.json"
    holdout.write(policy_ledger, policy_attempts)
    lock = directory / "policy-lock.json"
    lock_sha = holdout.lock_policies(cohort, manifest_sha, policy_inbox, policy_ledger, lock)[
        "sha256"
    ]
    issued = directory / "issued"
    issue_sha = holdout.issue(cohort, manifest_sha, lock, lock_sha, issued)["sha256"]
    run = (cohort, manifest_sha, lock, lock_sha, issued, issue_sha)
    issuance = read(issued / "issuance.json")
    sealed = {}
    scorer_sha = scoring.scorer_sha256()
    for role in scoring.ROLES:
        inbox = directory / f"{role}-inbox"
        inbox.mkdir()
        attempts = {}
        for slot, packet_sha in issuance["packet_sha256"][role].items():
            index = int(slot.removeprefix("case-"))
            author = f"{role}-{index}"
            attempts[slot] = terminal(
                author, "timeout" if role == "direct" and index == 5 else "completed"
            )
            response = {"author": author, "packet_sha256": packet_sha}
            path = inbox / f"{slot}.json"
            if role == "direct":
                if index == 3:
                    path.write_bytes(b"{broken JSON")
                elif index in (1, 2, 4):
                    holdout.write(path, response | {"answer": "non_entailment"})
                continue
            fact = "q" if index == 5 else "p"
            holdout.write(
                path,
                response
                | {
                    "status": "translated",
                    "claim": {
                        "claim_id": slot,
                        "premise": (
                            {"op": "ref", "symbol_id": fact}
                            if index in (1, 2)
                            else {"op": "not", "arg": {"op": "ref", "symbol_id": fact}}
                        ),
                        "conclusion": {"op": "ref", "symbol_id": "q"},
                        "source_text": "Changed target"
                        if role == "reference_facts" and index == 5
                        else cases[slot]["question"],
                    },
                },
            )
        attempt_path = directory / f"{role}-attempts.json"
        holdout.write(attempt_path, attempts)
        receipt = directory / f"{role}.json"
        seal = scoring.seal(*run, role, inbox, attempt_path, receipt, scorer_sha=scorer_sha)
        sealed[role] = (receipt, seal["sha256"])
    assert not custody_path.exists()
    holdout.write(custody_path, custody_data)
    reference_path = directory / "reference.json"
    reference_sha = holdout.write(
        reference_path,
        {
            "protocol": scoring.REFERENCE_PROTOCOL,
            "archive_sha256": holdout.RELEASE_SHA256,
            "selection_sha256": selection_sha,
            "cases": reference,
        },
    )
    return run, sealed, reference_path, reference_sha


def test_seal_and_score_a_complete_synthetic_run(tmp_path):
    run, sealed, reference, reference_sha = synthetic_trial(tmp_path)
    direct = read(sealed["direct"][0])["cases"]
    assert base64.b64decode(direct["case-003"]["raw_b64"]) == b"{broken JSON"
    assert direct["case-003"]["status"] == "invalid"
    assert direct["case-005"]["status"] == "timeout"
    assert direct["case-006"]["status"] == "missing"
    formal = read(sealed["extract"][0])["cases"]
    assert formal["case-003"]["status"] == "blocked_policy"
    assert formal["case-001"]["verification"]["finding"] == "VALID"
    assert formal["case-004"]["verification"]["finding"] == "SATISFIABLE_BUT_NOT_ENTAILED"
    assert formal["case-004"]["prediction"] == "non_entailment"
    assert formal["case-005"]["verification"]["finding"] == "INVALID"
    assert read(sealed["reference_facts"][0])["cases"]["case-005"]["status"] == "invalid"

    output = tmp_path / "scored"
    summary = scoring.score(
        *run,
        reference,
        reference_sha,
        sealed,
        output,
        scorer_sha=scoring.scorer_sha256(),
    )
    assert summary["decision"] == "expand"
    assert summary["cases"] == 6
    assert summary["arms"]["direct"]["wrong"] == 2
    assert summary["arms"]["extract"]["correct"] == 4
    assert summary["favorable_sections"] == 2
    result = read(output / "summary.json")
    assert result["cost"]["formal_setup"]["attempts"] == 3
    assert result["cost"]["formal"]["attempts"] == 7
    assert result["cost"]["formal"]["billed"] is None
    assert result["by_section"]["1"]["cost_by_prefix"]["1"]["formal"]["attempts"] == 2
    assert result["by_section"]["1"]["cost_by_prefix"]["all"]["formal"]["attempts"] == 3
    assert result["by_section"]["1"]["cost_by_prefix"]["5"] is None
    assert len((output / "decisions.jsonl").read_text().splitlines()) == 6
    assert len((output / "policies.jsonl").read_text().splitlines()) == 3
    assert len((output / "witnesses.jsonl").read_text().splitlines()) == 7
    assert (output / "claims.jsonl").is_file()
    assert (output / "summary.csv").is_file()


def test_score_stops_at_receipt_tampering_or_reference_disagreement(tmp_path):
    run, sealed, reference, reference_sha = synthetic_trial(tmp_path)
    output = tmp_path / "scored"
    wrong = tmp_path / "tampered.json"
    wrong.write_bytes(sealed["direct"][0].read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Frozen input changed"):
        scoring.score(
            *run,
            reference,
            reference_sha,
            sealed | {"direct": (wrong, sealed["direct"][1])},
            output,
            scorer_sha=scoring.scorer_sha256(),
        )
    source = read(reference)
    source["cases"]["fixture_1"].update({"reference_entails": None, "discrepancy": True})
    different = tmp_path / "discrepancy.json"
    sha = holdout.write(different, source)
    result = scoring.score(
        *run,
        different,
        sha,
        sealed,
        output,
        scorer_sha=scoring.scorer_sha256(),
    )
    assert result["decision"] == "pause_reference_discrepancy"
    assert result["reference_discrepancies"] == 1
    assert result["arms"]["extract"]["other"]["reference_unresolved"] == 1
