"""Code replay must preserve the old experiment and exact generation frames."""
from pathlib import Path

import pytest
from app.llm.provider import FixtureStructuredOutputProvider
from app.translation import route_service

from bench import route_measurement as m
from bench.route_controls import fixture
from bench.route_measurement_replay import prepare_replay

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def frozen_parent(tmp_path):
    public, goal, theory, situation = fixture("open_grant", {"a": True})
    base = tmp_path / "corpus"
    m.write(base / "dev.json", [{"id": "example", "url": "policy", "question": public.question,
        "scenario": public.scenario, "not_answerable": False, "answers": [["yes", []]], "evidences": []}])
    m.write(base / "documents.json", [{"url": "policy", "contents": public.policy_text.split("\n")}])
    parent = tmp_path / "parent"
    m.prepare(base, parent)
    m.advance(parent, FixtureStructuredOutputProvider([goal, theory, situation]), {"model": "fixture"})
    return parent


def inventory(root):
    return {p.relative_to(root).as_posix(): m.sha(p) for p in root.rglob("*") if p.is_file()}


def test_replay_preserves_parent_receipts_and_separate_identity(frozen_parent, tmp_path):
    before = inventory(frozen_parent)
    out = tmp_path / "replay"
    summary = prepare_replay(frozen_parent, ROOT, out)
    assert summary["new_model_calls"] == 0
    assert summary["reused_replies"] == {"goal": 1, "policy": 1, "scenario": 1}
    assert summary["experiment_id"] != summary["parent_experiment_id"]
    assert inventory(frozen_parent) == before
    assert (out / "decision-freeze.json").exists()
    assert not (out / "scores.json").exists()
    for phase in ("goal", "policy", "scenario"):
        for suffix in ("request.json", "response.json"):
            assert m.read(out / "items/example" / f"{phase}.{suffix}") == m.read(frozen_parent / "items/example" / f"{phase}.{suffix}")
    scored = m.score(out)
    assert scored["generation_provenance"]["mode"] == "code_replay_with_offline_replies"
    assert scored["generation_provenance"]["reused_bound_responses"] == 3
    assert scored["tracks"]["unconditional_binary"]["binary"]["TP"] == 1


def test_changed_request_requires_new_fill_instead_of_rebinding(frozen_parent, tmp_path, monkeypatch):
    monkeypatch.setitem(route_service.PROMPTS, "goal", route_service.PROMPTS["goal"] + "\nNew request contract.\n")
    out = tmp_path / "replay"
    summary = prepare_replay(frozen_parent, ROOT, out)
    assert summary["reused_replies"] == {}
    assert summary["progress"] == {"pending:goal": 1}
    assert not (out / "items/example/goal.response.json").exists()
    with pytest.raises(ValueError, match="pending"):
        m.score(out)


def test_parent_verification_fails_before_creating_replay(frozen_parent, tmp_path):
    response = frozen_parent / "items/example/goal.response.json"
    response.write_text(response.read_text() + " ")
    out = tmp_path / "replay"
    with pytest.raises(ValueError, match="parent checkpoint verification failed"):
        prepare_replay(frozen_parent, ROOT, out)
    assert not out.exists()


def test_replay_originals_and_admissions_remain_bound(frozen_parent, tmp_path):
    out = tmp_path / "replay"
    prepare_replay(frozen_parent, ROOT, out)
    original = out / "replay-inputs/items/example/policy.response.json"
    original.write_text(original.read_text() + " ")
    with pytest.raises(ValueError, match="inputs changed"):
        m.verify(out)


def test_unfinished_parent_cannot_be_replayed(frozen_parent, tmp_path):
    (frozen_parent / "decision-freeze.json").unlink()
    with pytest.raises(ValueError, match="freeze the complete parent"):
        prepare_replay(frozen_parent, ROOT, tmp_path / "replay")


def test_contract_upgrade_reuses_only_unchanged_goal_frame(frozen_parent, tmp_path):
    from app.translation import construct_service
    out = tmp_path / "constructs"
    result = prepare_replay(frozen_parent, ROOT, out, source_protocol=construct_service.PROTOCOL)
    assert result['reused_replies'] == {'goal': 1}
    assert result['progress'] == {'pending:policy': 1}
    assert not (out / 'items/example/policy.response.json').exists()
    request = m.read(out / 'items/example/policy.request.json')
    assert request['protocol'] == construct_service.PROTOCOL
    assert 'source_units' in request['payload']
    assert m.read(out / 'run.json')['source_protocol'] == construct_service.PROTOCOL


def pending_parent(parent, tmp_path):
    # Reconstruct the public corpus without reading its evaluation references.
    row = m.read(parent / 'public.json')[0]
    from app.translation.decision import fingerprint

    from bench import paired_decision
    out = tmp_path / 'pending'
    out.mkdir()
    for name in ('public.json', 'evaluation/annotations.json', 'evaluation/tracks.json'):
        import shutil
        dst = out / name
        dst.parent.mkdir(exist_ok=True)
        shutil.copy2(parent / name, dst)
    manifest = m.read(parent / 'run.json')
    manifest.pop('experiment_id')
    manifest['implementation'] = paired_decision.implementation()
    manifest['experiment_id'] = fingerprint(manifest)
    m.write(out / 'run.json', manifest)
    m.advance(out)
    request = m.read(out / 'items' / row['id'] / 'goal.request.json')
    receipt = m.read(parent / 'items' / row['id'] / 'goal.response.json')
    assert request['request_sha256'] == receipt['request_sha256']
    m.write(out / 'items' / row['id'] / 'goal.response.json', receipt)
    m.advance(out)
    return out


def test_phase_boundary_replay_seals_pending_parent_without_premature_score(frozen_parent, tmp_path):
    parent = pending_parent(frozen_parent, tmp_path)
    before = inventory(parent)
    out = tmp_path / 'phase-replay'
    result = prepare_replay(parent, ROOT, out, allow_pending_parent=True)
    assert result['reused_replies'] == {'goal': 1}
    assert result['progress'] == {'pending:policy': 1}
    manifest = m.read(out / 'run.json')
    assert manifest['replay']['protocol'] == 'phase-replay-v1'
    assert manifest['replay']['parent_complete'] is False
    assert manifest['replay']['parent_decision_freeze_sha256'] is None
    assert inventory(parent) == before
    assert m.read(out / 'replay-inputs/parent-checkpoint.json') == before
    assert not (out / 'decision-freeze.json').exists()
    with pytest.raises(ValueError, match='pending'):
        m.score(out)
    snapshot = out / 'replay-inputs/parent-checkpoint.json'
    snapshot.write_text(snapshot.read_text() + ' ')
    with pytest.raises(ValueError, match='inputs changed'):
        m.verify(out)


def test_pending_parent_still_requires_validated_journal(frozen_parent, tmp_path):
    parent = pending_parent(frozen_parent, tmp_path)
    result = parent / 'items/example/result.json'
    result.write_text(result.read_text() + ' ')
    with pytest.raises(ValueError, match='parent checkpoint verification failed'):
        prepare_replay(parent, ROOT, tmp_path / 'invalid-phase-replay', allow_pending_parent=True)
