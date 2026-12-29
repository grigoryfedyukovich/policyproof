import pytest

from bench.policy_disagreement import r87_audit, r87_score, r87_trial
from bench.policy_disagreement.study import digest, stable, write


def case(*, fallback=False, expected="open", direct="yes", formal="open"):
    return {
        "expected": expected,
        "answers": {"direct": direct, "formal": formal, "hybrid": direct if fallback else formal},
        "fallback_routed": fallback,
        "completion_indices": [0, 1],
    }


def test_ensemble_compares_complete_outcome_sets_and_keeps_open():
    request = case()
    matched = r87_score.decision_paths(request, "10", "01")
    assert matched["replacement"] == {"verdict": "open", "route": "formal"}
    assert matched["agreement"] == {"verdict": "open", "route": "semantic_agreement"}
    different = r87_score.decision_paths(request, "10", "00")
    assert different["replacement"] == {"verdict": "no", "route": "formal"}
    assert different["agreement"] == {"verdict": "yes", "route": "semantic_disagreement"}


def test_ensemble_preserves_the_original_on_unavailable_challenger_or_prior_fallback():
    assert r87_score.decision_paths(case(), "10", None)["agreement"] == {
        "verdict": "open",
        "route": "challenger_unavailable",
    }
    assert r87_score.decision_paths(case(), "10", None)["replacement"] == {
        "verdict": "yes",
        "route": "challenger_unavailable",
    }
    expected = {"verdict": "yes", "route": "original_fallback"}
    assert r87_score.decision_paths(case(fallback=True, formal="unanswered"), None, "00") == {
        "replacement": expected,
        "agreement": expected,
    }


def test_audit_distinguishes_agreement_on_an_error_from_different_errors():
    result = r87_audit.transition(
        [
            case(expected="open", direct="yes", formal="no"),
            case(expected="open", direct="no", formal="no"),
            case(expected="open", direct="yes", formal="open"),
        ]
    )
    assert result["both_wrong"] == 2
    assert result["both_wrong_verdicts"] == {"same": 1, "different": 1}
    assert result["hybrid_only"] == 1


def test_sol_capture_requires_the_registered_observed_model(monkeypatch, tmp_path):
    stage = tmp_path / "sol" / r87_trial.PHASE / "jobs" / "fixture"
    stage.mkdir(parents=True)
    blob = stable({"status": "abstain"})
    (stage / "first-message.bin").write_bytes(blob)
    write(stage / "packet.json", {})
    terminal = {
        "status": "captured",
        "observed": {
            "model": r87_trial.MODELS["luna"],
            "effort": "medium",
        },
        "sessions": ["fixture"],
        "response_sha256": digest(blob),
        "usage": {"output_tokens": 10},
    }
    path = stage / "terminal.json"
    write(path, terminal)
    job = {"task": "family", "job_id": "fixture"}
    with pytest.raises(ValueError, match="registered model"):
        r87_trial.rows(tmp_path, "sol", [job])
    terminal["observed"]["model"] = r87_trial.MODELS["sol"]
    path.write_bytes(stable(terminal))
    monkeypatch.setattr(r87_trial.checks, "admit", lambda *_: {"status": "abstain"})
    assert r87_trial.rows(tmp_path, "sol", [job])["family"]["status"] == "abstain"
