"""The bundled frozen counterfactual audit must reject stale or modified inputs."""
from __future__ import annotations
import json
from pathlib import Path
import pytest

from bench import b0plus_branch_challenge as challenge
from scripts import run_step3s_branch_challenge as runner


def test_fixed_cohort_requires_pinned_evidence_and_replay_core():
    scenario,witness,dossiers=challenge.load_verified()
    assert len(dossiers)==2 and witness['rule_id']=='r-007'
    assert challenge.refs(scenario['premise'])==challenge.BASE_SYMBOLS


def test_counterfactual_cases_are_not_promoted():
    data=challenge.analyze()
    assert data['release_certified'] is False
    assert data['source_applicability_certified'] is False
    assert data['observations']['source_defect_proved'] is False
    assert [x['status'] for x in data['cases']]==[
        'entailed','not_entailed','not_entailed','entailed','not_entailed']
    assert all(x['release_certified'] is False for x in data['cases'])


def test_tampered_manifest_cannot_change_evidence(tmp_path, monkeypatch):
    for name in ['MANIFEST.json','formalize_car.json','formalize_car.prompt.txt','scenario.json','question.json']:
        (tmp_path/name).write_bytes((challenge.SNAPSHOT/name).read_bytes())
    (tmp_path/'scenario.json').write_bytes((tmp_path/'scenario.json').read_bytes()+b' ')
    monkeypatch.setattr(challenge,'SNAPSHOT',tmp_path)
    with pytest.raises(ValueError,match='hash mismatch'):
        challenge.load_verified()


def test_missing_snapshot_is_explicit_failure(tmp_path, monkeypatch):
    (tmp_path/'MANIFEST.json').write_bytes((challenge.SNAPSHOT/'MANIFEST.json').read_bytes())
    monkeypatch.setattr(challenge,'SNAPSHOT',tmp_path)
    with pytest.raises(ValueError, match='Missing bundled frozen evidence'):
        challenge.load_verified()


def test_runner_idempotent_and_refuses_overwrite(tmp_path):
    output=tmp_path/'audit'
    assert runner.run(output)==output
    assert runner.run(output)==output
    assert (output/'branch_challenge.md').is_file()
    (output/'branch_challenge.md').write_text('changed')
    with pytest.raises(ValueError,match='Existing output differs'):
        runner.run(output)


def test_rule_condition_is_unchanged_by_case_generation():
    _,witness,_=challenge.load_verified()
    activation=challenge.antecedent_for_rule(witness)
    assert challenge.refs(activation)=={challenge.TRADING_CORE,challenge.LATE_REG}
    variant=challenge.case_premise(challenge.BASE_SYMBOLS,negative={challenge.DORMANT})
    assert challenge.entails_boolean(variant,activation)['status']=='entailed'


def test_invalid_negative_declaration_rejected():
    with pytest.raises(ValueError,match='Negative symbols'):
        challenge.case_premise({'x'},negative={'y'})
