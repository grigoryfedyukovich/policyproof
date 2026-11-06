"""Frozen opposite-polarity witnesses, without model calls or benchmark labels."""

import copy

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v33 as targets
import test_commitment_repair_v35 as authoring

from bench import commitment_repair_v39 as native


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    native.v1._write(path, native.canonical(value))
    return path


def rehash(view):
    view["sha256"] = native.digest({k: v for k, v in view.items() if k != "sha256"})
    return view


@pytest.fixture
def prepared(tmp_path):
    public = write(tmp_path / "public.json", booking.PUBLIC)
    target = write(tmp_path / "target.json", targets.sealed())
    initial = tmp_path / "initial"
    native.prepare(public, None, target, initial, development=True)
    write(initial / "response.json", authoring.initial(open_parent=True))
    result = native.collect(initial)
    parent = write(tmp_path / "parent.json", result["candidate"])
    repair = tmp_path / "repair"
    native.prepare(public, parent, target, repair, initial_job=initial, development=True)
    payload = native.v1._decode((repair / "request.json").read_bytes())["payload"]
    return repair, payload


def controlled_view(payload):
    view = copy.deepcopy(payload["authoring_view"])
    view["agenda_witnesses"] = {
        "yes": {"member": True, "current": True, "can_book": True},
        "no": {"member": True, "current": False, "can_book": False},
    }
    view["repair_agenda"]["witness_differing_input_ids"] = ["current"]
    return rehash(view)


def different_fresh_witnesses(monkeypatch, *, yes_current=False):
    assess_initial = native.assess_initial

    def replay(*args, **kwargs):
        result = assess_initial(*args, **kwargs)
        if result.get("answer") == "abstain" and "after" in result:
            result = copy.deepcopy(result)
            result["after"]["yes"]["model"] = {
                "member": True,
                "current": yes_current,
                "can_book": True,
            }
            result["after"]["no"]["model"] = {
                "member": True,
                "current": False,
                "can_book": False,
            }
        return result

    monkeypatch.setattr(native, "assess_initial", replay)


def verify(payload, view):
    return native.verify_authoring_view(
        payload["public"], payload["parent"], payload["sealed_target"], view
    )


def test_different_valid_fresh_witnesses_do_not_change_authoring_authority(prepared, monkeypatch):
    _, payload = prepared
    view = controlled_view(payload)
    different_fresh_witnesses(monkeypatch)
    assert (
        native.core.repair_agenda(
            native.assess_initial(
                payload["public"], view["initial"], sealed_target=payload["sealed_target"]
            )
        )["witness_differing_input_ids"]
        == []
    )
    assert verify(payload, view) == native.Initial.model_validate(view["initial"]).model_dump(
        mode="json"
    )


@pytest.mark.parametrize(
    "tamper",
    [
        lambda v: v["agenda_witnesses"]["yes"].update(member=False),
        lambda v: v["agenda_witnesses"]["no"].update(can_book=True),
        lambda v: v["agenda_witnesses"]["yes"].update(can_book=False),
        lambda v: v["agenda_witnesses"]["yes"].update(current=1),
        lambda v: v["agenda_witnesses"]["yes"].update(undeclared=True),
        lambda v: v["agenda_witnesses"]["yes"].pop("current"),
        lambda v: v["repair_agenda"].update(witness_differing_input_ids=[]),
        lambda v: v["repair_agenda"].update(owner="retention_or_independent_semantic_audit"),
        lambda v: v.update(agenda_witnesses=None),
        lambda v: v["initial"]["uncertainties"][0].update(uncertainty_id="different_unknown"),
    ],
)
def test_forged_witnesses_hints_or_changed_agenda_still_fail(prepared, tamper):
    _, payload = prepared
    view = controlled_view(payload)
    tamper(view)
    with pytest.raises((ValueError, KeyError)):
        verify(payload, rehash(view))


@pytest.mark.parametrize("field", ["public_sha256", "candidate_sha256", "target_sha256"])
def test_rehashed_context_changes_do_not_erase_bindings(prepared, field):
    _, payload = prepared
    view = controlled_view(payload)
    view[field] = "0" * 64
    with pytest.raises(ValueError, match="binding changed"):
        verify(payload, rehash(view))


def test_prepare_collect_recovery_survives_changed_fresh_witness_choice(prepared, monkeypatch):
    directory, payload = prepared
    original = copy.deepcopy(payload)
    # Pick a valid fresh pair whose hint differs from the actually frozen pair.
    hint = payload["authoring_view"]["repair_agenda"]["witness_differing_input_ids"]
    different_fresh_witnesses(monkeypatch, yes_current=not bool(hint))
    write(
        directory / "response.json",
        dict(
            action="edit",
            intent="correct",
            defect_kind="observation_support",
            reason="Ground the current-card fact explicitly supplied in the question.",
            evidence=[dict(source="question", quote="my current card")],
            observation_operations=[
                dict(
                    operation="add",
                    observation=authoring.initial()["observations"][1],
                    reason="The question explicitly supplies the current-card fact.",
                )
            ],
            uncertainties=[],
            uncertainty_reason=dict(
                reason="Resolve the existing card uncertainty from the question.",
                evidence=[dict(source="question", quote="my current card")],
            ),
        ),
    )
    result = native.collect(directory)
    assert result["answer"] == "yes", result
    assert result["errors"] == []
    native.verify_certificate(
        payload["public"], result["candidate"], payload["sealed_target"], result["certificate"]
    )
    assert native.v1._decode((directory / "request.json").read_bytes())["payload"] == original


@pytest.mark.parametrize(
    "sort,value",
    [("Int", True), ("Real", "1/0"), ("Real", "NaN"), ("Enum", 2)],
)
def test_witness_value_sort_and_complete_enum_domain_are_checked(sort, value):
    # The shared Logic verifier supports enumerations as well as the currently
    # exposed native Bool/Int/Real authoring sorts. A forged enum assignment must
    # satisfy the complete declared domain, not merely all explicit rule bodies.
    parent = {
        "declarations": [
            dict(symbol_id="answer", sort="Bool", role="decision"),
            dict(
                symbol_id="quantity",
                sort={"kind": "Enum", "enum_id": "choice"} if sort == "Enum" else sort,
                role="fact",
            ),
        ],
        "rules": [],
        "premise": dict(op="bool", bool_value=True),
        "query": dict(op="ref", symbol_id="answer"),
        "outputs": ["answer"],
    }
    if sort == "Enum":
        parent["declarations"].append(
            dict(kind="enum", role="enum", enum_id="choice", members=["first", "second"])
        )
    replay = dict(candidate=parent, validation_stage="uncertainty")
    agenda = native.core.repair_agenda(replay)
    view = dict(
        timeout_ms=2000,
        repair_agenda=agenda,
        agenda_witnesses={
            "yes": dict(answer=True, quantity=value),
            "no": dict(answer=False, quantity=0),
        },
    )
    with pytest.raises(ValueError):
        native._verify_agenda(parent, view, replay)
