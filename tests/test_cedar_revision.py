from pathlib import Path
from subprocess import CompletedProcess

import pytest
from app.dsl.ast import Expr
from app.verifier import cedar


@pytest.fixture
def cedar_stub(tmp_path, monkeypatch):
    """Provide independent finite tables through the native decision interface."""
    binary = tmp_path / "cedar"
    binary.write_bytes(b"test executable identity")
    calls = []

    class NativeTables:
        def __init__(self, binary_path, work, before, after):
            assert binary_path == binary
            assert work.is_dir()
            assert before.cedar == b"before"
            assert after.cedar == b"after"

        def validate(self, revision):
            calls.append(("validate", revision))

        def decide(self, revision, profile):
            calls.append((revision, profile))
            return profile[0] if revision == "before" else profile[1]

    def version(binary_path, *args):
        assert binary_path == binary
        assert args == ("--version",)
        return CompletedProcess(args, 0, cedar.CEDAR_VERSION + "\n", "")

    monkeypatch.setattr(cedar, "_Cedar", NativeTables)
    monkeypatch.setattr(cedar, "_native", version)
    return binary, calls


def test_compare_exhausts_both_directions_and_replays_witnesses(cedar_stub):
    binary, calls = cedar_stub
    result = cedar.compare_cedar_revisions(
        cedar.CedarRevision(b"before", Expr.ref("member")),
        cedar.CedarRevision(b"after", Expr.ref("owner")),
        cedar=binary,
    )

    assert result.classification == "mixed"
    assert (result.profiles, result.decisions_checked) == (64, 128)
    assert len(result.before_allowed) == len(result.after_allowed) == 32
    assert result.withdrawn == tuple(f"10{i:04b}" for i in range(16))
    assert result.added == tuple(f"01{i:04b}" for i in range(16))
    assert result.witnesses == dict.fromkeys(result.withdrawn, (True, False)) | dict.fromkeys(
        result.added, (False, True)
    )
    assert calls.count(("validate", "before")) == calls.count(("validate", "after")) == 1
    assert len(calls) == 2 + 128 + 2 * len(result.witnesses)


def test_rejects_formula_drift_even_before_differencing_native_tables(cedar_stub):
    binary, _ = cedar_stub
    with pytest.raises(cedar.CedarComparisonError, match="before profile 000000"):
        cedar.compare_cedar_revisions(
            cedar.CedarRevision(b"before", Expr.boolean(True)),
            cedar.CedarRevision(b"after", Expr.ref("owner")),
            cedar=binary,
        )


def test_rejects_unknown_formula_symbol_before_native_execution(cedar_stub):
    binary, calls = cedar_stub
    with pytest.raises(ValueError, match="unknown symbol: admin"):
        cedar.compare_cedar_revisions(
            cedar.CedarRevision(b"before", Expr.ref("admin")),
            cedar.CedarRevision(b"after", Expr.ref("owner")),
            cedar=binary,
        )
    assert not calls


def test_cedar_error_with_denial_is_unresolved(tmp_path, monkeypatch):
    native = cedar._Cedar(
        Path("unused"),
        tmp_path,
        cedar.CedarRevision(b"before", Expr.boolean(False)),
        cedar.CedarRevision(b"after", Expr.boolean(False)),
    )

    def reported_error(_binary, *args):
        return CompletedProcess(args, 2, "DENY\n", "policy evaluation error")

    monkeypatch.setattr(cedar, "_native", reported_error)
    with pytest.raises(cedar.CedarComparisonError, match="profile 000000 unresolved"):
        native.decide("before", (False,) * 6)
