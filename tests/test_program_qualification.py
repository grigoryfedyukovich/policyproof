import json
import zipfile

import pytest
from app.translation import source_program_service as service
from app.translation.clause_pack_validation import validate_pack

from bench import obligation_measurement as c
from bench import program_qualification as q
from tests.test_obligation_measurement import fill


def test_blind_controls_are_small_and_expected_answers_stay_out_of_public_packs(tmp_path):
    out, archive = tmp_path / "qualification", tmp_path / "tasks.zip"
    result = q.prepare(out, archive)
    assert result["items"] == 15 and result["documents"] == result["tasks"] == 9
    assert not result["expected_answers_exported"]
    with zipfile.ZipFile(archive) as z:
        assert all("qualification" not in n for n in z.namelist())
        frontier = json.loads(z.read("frontier.json"))
        for task in frontier["tasks"]:
            frame = json.loads(z.read(task["task"] + "/request.json"))
            assert frame["phase"] == "source_program"
            assert (
                not {"question", "scenario", "expected", "expected_answer"}
                & frame["payload"].keys()
            )
            assert json.loads(z.read(task["task"] + "/response.json"))["response"] is None
    assert validate_pack(archive)["submitted"] == 0
    with pytest.raises(ValueError, match="freeze every"):
        q.report(out)


@pytest.mark.parametrize("damage", [False, True])
def test_fixture_replay_exercises_the_gate_but_is_explicitly_not_model_quality(tmp_path, damage):
    out = tmp_path / "qualification"
    q.prepare(out)
    controls = {item: values for item, values, _ in q.cases()}
    programs = {
        service.source_request(values[0].policy_text)["request_sha256"]: values[2]
        for values in controls.values()
    }
    n = 0
    while c.frontier(out)["tasks"]:
        source, returned = tmp_path / f"tasks-{n}.zip", tmp_path / f"filled-{n}.zip"
        c.export(out, source)

        def choose(task):
            if task["phase"] == "source_program":
                return programs[task["id"]]
            values = controls[task["id"]]
            if task["phase"] == service.ITEM_PHASE:
                return values[3]
            assert task["phase"] == "scenario"
            if damage and task["id"] == "control-01":
                return {"observations": [], "issues": [], "diagnostics": []}
            return values[4]

        fill(source, returned, choose)
        assert validate_pack(returned)["ready_for_intake"]
        c.import_replies(out, returned)
        c.advance(out)
        n += 1
        assert n <= 3, "all controls should finish without repair using exact valid fixtures"
    before = c.snapshot(out)
    result = q.report(out)
    assert result["gate_passed"] is not damage
    assert result["passed"] == (14 if damage else 15)
    assert "not fresh model quality" in result["qualification"]
    assert c.snapshot(out) == before
