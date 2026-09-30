from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BENCH = _REPO_ROOT / "bench"
if str(_BENCH) not in sys.path:
    sys.path.insert(0, str(_BENCH))


def _load_batch_run():
    spec = importlib.util.spec_from_file_location("batch_run", _BENCH / "batch_run.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # dataclass field-type resolution needs the module registered in
    # sys.modules under its own name before exec_module runs.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_batch_run = _load_batch_run()


# ---------------------------------------------------------------------------
# classify_result -- pure function, no subprocesses. This is the actual
# resilience logic under test: every real-world failure mode arc_bench.py
# can produce must land in the right bucket (scored vs unscored), and
# nonzero exit / timeout / zero output must never silently vanish or get
# misclassified as a successful scored item.
# ---------------------------------------------------------------------------


def test_classify_scored_pass() -> None:
    stdout = (
        "  PASS  verdict: yes  \u2014  item dev-26\n"
        "  Ground truth: yes   \u2192   TRUE POSITIVE \u2014 correct approval\n"
        "  Score           : TP\n"
    )
    o = _batch_run.classify_result(
        "dev-26", returncode=0, stdout=stdout, stderr="", timed_out=False, wall_seconds=1.2,
    )
    assert o.bucket == "scored"
    assert o.verdict == "PASS"
    assert o.verdict_word == "yes"
    assert o.ground_truth == "yes"
    assert o.scoring_label == "TRUE POSITIVE \u2014 correct approval"
    assert o.evaluation_code == "TP"


def test_classify_scored_fail() -> None:
    stdout = (
        "  FAIL  verdict: no  \u2014  item dev-5\n"
        "  Ground truth: no   \u2192   TRUE NEGATIVE \u2014 correct denial\n"
        "  Score           : TN\n"
    )
    o = _batch_run.classify_result(
        "dev-5", returncode=0, stdout=stdout, stderr="", timed_out=False, wall_seconds=1.0,
    )
    assert o.bucket == "scored"
    assert o.verdict == "FAIL"
    assert o.evaluation_code == "TN"


def test_classify_scored_deferred_non_yes_no_ground_truth() -> None:
    """Non-yes/no ground truth still parses as scored -- it's a legitimate
    abstain, not a failure -- with ground_truth/scoring_label carrying the
    "not a simple yes/no" text rather than a TRUE/FALSE POSITIVE label.
    """
    stdout = (
        "  DEFERRED  verdict: abstain  \u2014  item dev-0\n"
        "  Ground truth: within 10 days   \u2192   non-binary gold; prediction='abstain' is compared as ABSTAIN\n"
        "  Score           : ABSTAIN\n"
    )
    o = _batch_run.classify_result(
        "dev-0", returncode=0, stdout=stdout, stderr="", timed_out=False, wall_seconds=0.8,
    )
    assert o.bucket == "scored"
    assert o.verdict == "DEFERRED"
    assert o.ground_truth == "within 10 days"
    assert o.evaluation_code == "ABSTAIN"


def test_classify_scored_deferred_no_ground_truth_line_at_all() -> None:
    """"Not answerable from source text" items print no Ground truth line
    at all -- must still classify as scored, not unscored.
    """
    stdout = "  DEFERRED  verdict: abstain  \u2014  item dev-7\n"
    o = _batch_run.classify_result(
        "dev-7", returncode=0, stdout=stdout, stderr="", timed_out=False, wall_seconds=0.5,
    )
    assert o.bucket == "scored"
    assert o.verdict == "DEFERRED"
    assert o.ground_truth is None


def test_classify_scored_heuristic_pass() -> None:
    stdout = "  PASS_HEURISTIC  verdict: yes (heuristic)  \u2014  item dev-2\n"
    o = _batch_run.classify_result(
        "dev-2", returncode=0, stdout=stdout, stderr="", timed_out=False, wall_seconds=1.5,
    )
    assert o.bucket == "scored"
    assert o.verdict == "PASS_HEURISTIC"


def test_classify_timeout_always_unscored_even_with_partial_verdict_text() -> None:
    """A timeout must never be scored, even if (implausibly) a verdict-
    shaped fragment appears in whatever partial output was captured.
    """
    stdout = "  PASS  verdict: yes  \u2014  item dev-99\n"  # partial/garbage, should be ignored
    o = _batch_run.classify_result(
        "dev-99", returncode=None, stdout=stdout, stderr="", timed_out=True, wall_seconds=300.0,
    )
    assert o.bucket == "unscored"
    assert o.reason == "timeout"


def test_classify_zero_output_is_its_own_reason_not_nonzero_exit() -> None:
    """The exact symptom this whole script exists for: 36 of 71 items came
    back with 0-byte trace files. Must be distinguishable from an ordinary
    crash-with-a-stack-trace, and must be caught regardless of returncode
    (a hard kill can leave a nonstandard or even zero returncode).
    """
    o = _batch_run.classify_result(
        "syllo-40", returncode=0, stdout="", stderr="", timed_out=False, wall_seconds=45.0,
    )
    assert o.bucket == "unscored"
    assert o.reason == "zero_output"


def test_classify_zero_output_with_nonzero_returncode_still_zero_output() -> None:
    o = _batch_run.classify_result(
        "syllo-41", returncode=137, stdout="", stderr="", timed_out=False, wall_seconds=12.0,
    )
    assert o.bucket == "unscored"
    assert o.reason == "zero_output"


def test_classify_nonzero_exit_with_real_output_is_nonzero_exit_not_zero_output() -> None:
    o = _batch_run.classify_result(
        "dev-1", returncode=1, stdout="ERROR: no item with id 'dev-1'\n", stderr="",
        timed_out=False, wall_seconds=0.3,
    )
    assert o.bucket == "unscored"
    assert o.reason == "nonzero_exit"
    assert o.returncode == 1


def test_classify_killed_by_signal_reports_signal_number() -> None:
    """subprocess reports a negative returncode == -signal on POSIX when a
    child is killed by a signal (e.g. -9 for SIGKILL).
    """
    o = _batch_run.classify_result(
        "syllo-42", returncode=-9, stdout="", stderr="", timed_out=False, wall_seconds=8.0,
    )
    assert o.bucket == "unscored"
    assert o.reason == "zero_output"
    assert o.signal == 9


def test_classify_killed_by_signal_with_some_stderr_is_nonzero_exit() -> None:
    o = _batch_run.classify_result(
        "syllo-43", returncode=-11, stdout="some progress printed\n",
        stderr="Segmentation fault\n", timed_out=False, wall_seconds=3.0,
    )
    assert o.bucket == "unscored"
    assert o.reason == "nonzero_exit"
    assert o.signal == 11


def test_classify_clean_exit_no_verdict_found_is_its_own_reason() -> None:
    """returncode 0, non-empty output, but nothing matching the verdict
    line -- must not be silently treated as scored just because the exit
    code looked fine.
    """
    o = _batch_run.classify_result(
        "dev-3", returncode=0, stdout="some unrelated startup banner only\n",
        stderr="", timed_out=False, wall_seconds=0.1,
    )
    assert o.bucket == "unscored"
    assert o.reason == "no_verdict_found"


def test_classify_stderr_only_output_is_not_zero_output() -> None:
    """Output entirely on stderr (no stdout) still counts as "produced
    output" -- only genuinely empty stdout AND stderr is "zero_output".
    """
    o = _batch_run.classify_result(
        "dev-4", returncode=1, stdout="", stderr="Traceback (most recent call last): ...\n",
        timed_out=False, wall_seconds=2.0,
    )
    assert o.bucket == "unscored"
    assert o.reason == "nonzero_exit"


# ---------------------------------------------------------------------------
# enumerate_items -- item-range expansion
# ---------------------------------------------------------------------------


def test_item_range_expands_inclusive() -> None:
    import argparse
    args = argparse.Namespace(items=None, item_range="syllo:35:37", base=".", split="dev")
    assert _batch_run.enumerate_items(args) == ["syllo-35", "syllo-36", "syllo-37"]


def test_explicit_items_take_priority_over_range() -> None:
    import argparse
    args = argparse.Namespace(items="dev-1,dev-2", item_range="syllo:0:100", base=".", split="dev")
    assert _batch_run.enumerate_items(args) == ["dev-1", "dev-2"]


# ---------------------------------------------------------------------------
# _resolve_extra_args -- passthrough splitting on a bare "--"
# ---------------------------------------------------------------------------


def test_resolve_extra_args_splits_on_bare_double_dash() -> None:
    own, extra = _batch_run._resolve_extra_args(
        ["--items", "dev-1", "--", "--model", "llama3.1:latest"]
    )
    assert own == ["--items", "dev-1"]
    assert extra == ["--model", "llama3.1:latest"]


def test_resolve_extra_args_no_double_dash_is_all_own() -> None:
    own, extra = _batch_run._resolve_extra_args(["--items", "dev-1"])
    assert own == ["--items", "dev-1"]
    assert extra == []
