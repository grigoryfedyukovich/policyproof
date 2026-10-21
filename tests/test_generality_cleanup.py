"""Architecture boundaries and failure controls, independent of corpus cases."""

from __future__ import annotations

import ast
import json
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.dsl.ast import Claim, Expr, PolicyModule
from app.policy_builder.relation_rules import compose_envelope_from_atoms, default_condition_id
from app.verifier.verification import verify_claim

from bench import b0plus_local_eval as evaluation
from bench import make_heldout_split as splits
from bench import restore_refinement_round as recovery
from bench import run_ordinary_benchmark as ordinary
from bench.summarize_bench_logs import parse_log, summarize

ROOT = Path(__file__).resolve().parents[1]


def test_kernel_does_not_depend_on_benchmark_or_research():
    for path in (ROOT / "backend").rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            modules = (
                [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else []
            )
            assert all(m.split(".")[0] not in {"bench", "research", "scripts"} for m in modules), (
                path
            )


@pytest.mark.parametrize("action", ["enter archive", "operate printer", "release shipment"])
def test_conjunctive_grants_with_exceptions_across_unrelated_actions(action):
    # The source predicate can enable a grant only when BOTH conditions hold
    # and the exception is false. Absent grants never become explicit denials.
    atoms = [
        {
            "conditions": [{"label": "registered"}, {"label": "trained"}],
            "condition_logic": "all",
            "action": {"label": action, "modality": "may"},
            "relation": "enables",
            "exceptions": [{"label": "suspended"}],
        }
    ]
    env = compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")
    module = PolicyModule(
        module_id="synthetic", declarations=env["declarations"], rules=env["rules"]
    )
    target = next(d.symbol_id for d in module.declarations if getattr(d, "modality", None) == "may")
    for values in product((False, True), repeat=3):
        literals = []
        for label, value in zip(("registered", "trained", "suspended"), values, strict=True):
            ref = Expr.ref(default_condition_id(label))
            literals.append(ref if value else Expr(op="not", arg=ref))
        result = verify_claim(
            module=module,
            claim=Claim(
                claim_id="c",
                source_text="synthetic",
                premise=Expr(op="and", args=tuple(literals)),
                conclusion=Expr.ref(target),
            ),
        )
        assert result.finding.value == (
            "VALID" if values[0] and values[1] and not values[2] else "SATISFIABLE_BUT_NOT_ENTAILED"
        )


def test_partition_membership_ignores_labels_and_row_order():
    rows = [{"id": f"opaque-{i}", "answers": [["yes"]]} for i in range(30)]
    before = splits.build_manifest(rows, 0.4, "frozen", ["opaque-0"])
    changed = [{**r, "answers": [["no"]]} for r in reversed(rows)]
    assert before == splits.build_manifest(changed, 0.4, "frozen", ["opaque-0"])


def test_failed_process_and_preview_are_never_scored_as_commits():
    text = (
        "Materiality + consolidated trust dry-run: release_allowed=true; preview_verdict=yes\n"
        "Finding: VALID\n"
    )
    row = parse_log("opaque.txt", text, len(text))
    assert row.status == "incomplete" and row.score == ""
    text += "PASS verdict: yes — item opaque\nGround truth: yes → TRUE POSITIVE\nScore: TP\n"
    failed = parse_log("opaque.txt", text, len(text), returncode=1)
    assert failed.score == "" and summarize([failed])["binary_committed"] == 0
    abstain = parse_log(
        "opaque.txt",
        "DEFERRED verdict: abstain — item opaque\nGround truth: no → ABSTENTION\nScore: ABSTAIN\n",
        1,
    )
    assert summarize([abstain])["binary_scores"] == {"ABSTAIN": 1}


def test_source_snapshot_detects_added_deleted_and_modified_modules(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluation, "ROOT", tmp_path)
    for name in (
        "backend/a.py",
        "bench/runner.py",
        "pyproject.toml",
        "requirements.txt",
        "bench/policy_vocab.json",
        "docs/b0plus_sep15_decision_drivers.md",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("original")
    meta = {
        "base": str(tmp_path),
        "corpus_sha256": {},
        "source_manifest_version": 2,
        "runtime": evaluation.runtime_versions(),
        "source_sha256": {p: evaluation.digest(tmp_path / p) for p in evaluation.source_files()},
    }
    added = tmp_path / "backend/new.py"
    added.write_text("new")
    with pytest.raises(ValueError, match="file set changed"):
        evaluation.check_environment(meta)
    added.unlink()
    path = tmp_path / "backend/a.py"
    path.write_text("modified")
    with pytest.raises(ValueError, match="source changed"):
        evaluation.check_environment(meta)
    path.unlink()
    with pytest.raises(ValueError, match="file set changed"):
        evaluation.check_environment(meta)


def test_freeze_excludes_diagnostic_reviews(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "dev.json").write_text(json.dumps([{"id": "dev-0", "answers": [["yes"]]}]))
    args = SimpleNamespace(base=corpus, split="dev", root=tmp_path / "experiment")
    evaluation.init(args)
    bundle = args.root / "packs/dev-0"
    bundle.mkdir(parents=True)
    for name in evaluation.BASE_JSON:
        (bundle / name).write_text('{"filled": true}')
    for name in ("core_check.json", "consolidated_trust_preview.json", "refine_scenario.json"):
        (bundle / name).write_text('{"diagnostic": true}')
    (bundle / "question_semantic_audit.json").write_text(
        '{"supported": false, "reason": "mismatch"}'
    )
    evaluation.freeze(args)
    assert {p.name for p in (args.root / "frozen/dev-0").iterdir()} == (
        set(evaluation.BASE_JSON) | {"question_semantic_audit.json"}
    )


def test_advance_rechecks_dependencies_even_when_prompts_exist(tmp_path, monkeypatch):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "dev.json").write_text(json.dumps([{"id": "dev-0"}]))
    args = SimpleNamespace(base=corpus, split="dev", root=tmp_path / "experiment")
    evaluation.init(args)
    bundle = args.root / "packs/dev-0"
    bundle.mkdir(parents=True)
    (bundle / "formalize_car.json").write_text('{"atoms": []}')
    for phase in ("scenario", "question"):
        (bundle / f"{phase}.prompt.txt").write_text("old prompt")
    commands = []
    monkeypatch.setattr(evaluation, "run_stage", lambda cmd, log: commands.append(cmd) or True)
    evaluation.advance(args)
    assert len(commands) == 1 and "--advance-bundle" in commands[0]


def test_restore_rejects_stale_plan_before_writing(tmp_path):
    bundle = tmp_path / "opaque"
    originals = bundle / "refinement_history/round-0001/originals"
    originals.mkdir(parents=True)
    for name in ("formalize_car.json", "scenario.json", "question.json", "manifest.json"):
        (originals / name).write_text("old")
        (bundle / name).write_text("live")
    plan = recovery.build_restore_plan(bundle, originals.parent)
    (bundle / "scenario.json").write_text("changed after planning")
    with pytest.raises(ValueError, match="changed since preview"):
        recovery.apply_restore(plan)
    assert not (bundle / "refinement_history/recovery-backups").exists()
    assert (bundle / "scenario.json").read_text() == "changed after planning"


def test_ordinary_replay_discovers_corpus_ids_and_uses_copies(tmp_path, monkeypatch):
    base, work, output = tmp_path / "corpus", tmp_path / "work", tmp_path / "output"
    base.mkdir()
    (base / "train.json").write_text(json.dumps([{"id": "train-17"}, {"id": "train-42"}]))
    for item in ("train-17", "train-42"):
        bundle = work / item
        bundle.mkdir(parents=True)
        for name in evaluation.BASE_JSON:
            (bundle / name).write_text('{"original": true}')
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        if "--consume-bundle" in command:
            bundle = Path(command[command.index("--consume-bundle") + 1])
            assert bundle.parent == output / "packs"
            (bundle / "manifest.json").write_text('{"mutated": true}')
            item = command[command.index("--item") + 1]
            kwargs["stdout"].write(f"DEFERRED verdict: abstain — item {item}\nScore: ABSTAIN\n")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(ordinary.subprocess, "run", fake_run)
    assert ordinary.run(base, work, output, "train", 1) == 0
    assert len([c for c in commands if "--consume-bundle" in c]) == 2
    assert all(
        (work / item / "manifest.json").read_text() == '{"original": true}'
        for item in ("train-17", "train-42")
    )
    with pytest.raises(ValueError, match="already exists"):
        ordinary.run(base, work, output, "train", 1)
