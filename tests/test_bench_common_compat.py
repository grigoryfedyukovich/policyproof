"""Legacy binding contracts for the small shared benchmark primitives."""

from __future__ import annotations

import importlib
import pickle
from types import SimpleNamespace

import pytest

from bench import _common
from bench import b0plus_step3g_core_review as core
from bench import b0plus_step3h_replay_parity as replay
from bench import b0plus_step3i_premise_support as premise
from bench import b0plus_step3j_scope_obligations as scope
from bench import b0plus_step3k_domain_bridge as bridge


@pytest.mark.parametrize(
    ("value", "digest"),
    [
        ({}, "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"),
        (
            {"b": [True, None, 2.5], "a": "café"},
            "bf26a0842e2d348870171d2de1c069cdb8ed5d5787d86919d5280e5c94add2fe",
        ),
        (
            ["α", {"source": "line\nnext"}],
            "d88e71899e1df639f1a9ac18beb609a2905d2ef7a7eab1c37feae76d7568d950",
        ),
    ],
)
def test_original_digest_vectors(value, digest):
    # Values recorded by running the original uploaded Step 3G implementation.
    assert core.canonical_sha(value) == _common.canonical_sha(value) == digest


def test_legacy_hash_reads_replaced_json_and_hashlib_modules(monkeypatch):
    calls = []
    payload = {"original": True}

    def dumps(value, **kwargs):
        calls.append(("dumps", value, kwargs))
        return "é"

    def sha256(value):
        calls.append(("sha256", value))
        return SimpleNamespace(hexdigest=lambda: "sentinel-digest")

    monkeypatch.setattr(core, "json", SimpleNamespace(dumps=dumps))
    monkeypatch.setattr(core, "hashlib", SimpleNamespace(sha256=sha256))
    assert core.canonical_sha(payload) == "sentinel-digest"
    assert calls == [
        ("dumps", payload, {"sort_keys": True, "separators": (",", ":"), "ensure_ascii": False}),
        ("sha256", b"\xc3\xa9"),
    ]


def test_historical_import_aliases_keep_their_owners():
    assert replay._safe_dest is premise._safe_dest is scope._safe_dest is core._safe_dest
    assert replay.run_core_review is premise.run_core_review is core.run
    assert premise.canonical_sha is scope.canonical_sha is core.canonical_sha
    for name in (
        "b0plus_step3k_domain_bridge",
        "b0plus_step3l_role_scope",
        "b0plus_step3m_annotation_workflow",
        "b0plus_step3n_gap_diagnostics",
        "b0plus_step3o_signed_exclusions",
        "b0plus_step3p_semantic_sensitivity",
        "b0plus_step3q_fragment_review",
    ):
        module = importlib.import_module(f"bench.{name}")
        assert module.canonical_sha is core.canonical_sha
        assert module.require_hash is scope.require_hash
        assert module.EvidenceError is scope.EvidenceError


def test_requirement_alias_reads_legacy_hash_and_error_patches(monkeypatch):
    captured = []

    class PatchedEvidenceError(ValueError):
        pass

    monkeypatch.setattr(scope, "EvidenceError", PatchedEvidenceError)
    monkeypatch.setattr(scope, "canonical_sha", lambda value: captured.append(value) or "bound")
    # The downstream import must still run against Step 3J's live dependencies.
    assert bridge.require_hash({"data": 3, "evidence_sha256": "bound"}, "record") is None
    assert captured == [{"data": 3}]
    with pytest.raises(PatchedEvidenceError, match="^record: missing evidence digest$"):
        bridge.require_hash({}, "record")
    with pytest.raises(PatchedEvidenceError, match="^record: altered or malformed evidence digest$"):
        bridge.require_hash({"evidence_sha256": "wrong"}, "record")


def test_replacing_source_names_does_not_rebind_existing_imports(monkeypatch):
    original_hash = core.canonical_sha
    original_requirement = scope.require_hash
    monkeypatch.setattr(core, "canonical_sha", lambda value: "changed")
    monkeypatch.setattr(scope, "require_hash", lambda *args: "changed")
    assert scope.canonical_sha is original_hash
    assert bridge.canonical_sha is original_hash
    assert bridge.require_hash is original_requirement
    assert bridge.require_hash({"evidence_sha256": original_hash({})}, "record") is None


def test_legacy_error_and_functions_keep_pickle_identity():
    assert scope.EvidenceError.__module__ == "bench.b0plus_step3j_scope_obligations"
    assert scope.EvidenceError.__qualname__ == "EvidenceError"
    for value in (scope.EvidenceError, core.canonical_sha, core._safe_dest, scope.require_hash):
        assert pickle.loads(pickle.dumps(value)) is value
    error = pickle.loads(pickle.dumps(scope.EvidenceError("original message")))
    assert type(error) is scope.EvidenceError
    assert error.args == ("original message",)


@pytest.mark.parametrize("relative", ["frozen", "frozen/item/data.json", "runs", "runs/log.txt"])
def test_existing_destination_guards_are_preserved(tmp_path, relative):
    for safe_dest in (core._safe_dest, _common._safe_dest):
        with pytest.raises(ValueError, match="^output must not modify frozen files or run results$"):
            safe_dest(tmp_path, tmp_path / relative)
    target = tmp_path / "analysis" / "result.json"
    assert core._safe_dest(tmp_path, target) == target


def test_common_primitives_have_no_experiment_import_dependency():
    # A fresh interpreter demonstrates that new utilities need no CAR/SMT runner
    # merely to hash or check a report. Existing aliases above remain intact.
    import subprocess
    import sys
    from pathlib import Path

    result = subprocess.run(
        [sys.executable, "-c", (
            "import sys; from bench import _common; "
            "assert not any(name.startswith(('app.', 'bench.b0plus_', 'bench.arc')) "
            "for name in sys.modules); "
            "assert _common.canonical_sha({}) == "
            "'44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a'"
        )],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
