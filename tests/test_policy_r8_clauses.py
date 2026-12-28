import pytest
from app.compiler.evaluator import evaluate

from bench.policy_disagreement.r8_clauses import Reading, admit, compose, packet, sentences
from bench.policy_disagreement.study import digest, stable

SOURCE = (
    "A member may read. Deny by default.\n\n"
    "Suspension forbids reading. A suspended owner's reading is an exception to this restriction."
)
GRANT = {
    "rules": [{"effect": "permit", "when": {"action": "read", "groups": [{"member": True}]}}],
    "reason": "Membership grants reading.",
}
DENIAL = {
    "rules": [{"effect": "forbid", "when": {"action": "read", "groups": [{"suspended": True}]}}],
    "reason": "Apply the suspension rule.",
}
EXCEPTION = {
    "attachments": [
        {
            "target_sentence": "source:p0002.s01",
            "target_effect": "forbid",
            "target_action": "read",
            "exception": {"action": "read", "groups": [{"owner": True}]},
        }
    ],
    "reason": "The exception belongs to the suspension rule.",
}


def test_host_combines_grants_overrides_exceptions_and_literal_source_spans():
    anchors = sentences(SOURCE)
    choices = {
        key: Reading.model_validate(reading)
        for key, reading in zip(
            (key for key, row in anchors.items() if not row.structural_note),
            (GRANT, DENIAL, EXCEPTION),
            strict=True,
        )
    }
    expression, provenance = compose(anchors, choices)
    assert not evaluate(expression, dict(edit=False, member=False, owner=True, suspended=True))
    assert evaluate(expression, dict(edit=False, member=True, owner=True, suspended=True))
    assert not evaluate(expression, dict(edit=False, member=True, owner=False, suspended=True))
    assert not evaluate(expression, dict(edit=True, member=True, owner=True, suspended=False))
    for row in provenance["rules"]:
        assert SOURCE[row["span"]["start"] : row["span"]["end"]] == anchors[row["sentence"]].text
    assert provenance["attachments"] == [{"from": "source:p0002.s02", "to_rule": 1}]
    without_restriction = {
        key: value for key, value in choices.items() if key != "source:p0002.s01"
    }
    with pytest.raises(ValueError, match="every normative sentence"):
        compose(anchors, without_restriction)


def test_invalid_local_restriction_preserves_its_independent_sibling():
    template = packet(SOURCE, "source:p0002")
    job = {"author": "fixture", "packet_sha256": digest(stable(template))}
    raw = stable(
        job
        | {
            "sentences": {
                "source:p0002.s01": {"status": "interpreted", "readings": [GRANT]},
                "source:p0002.s02": {"status": "interpreted", "readings": [EXCEPTION]},
            }
        }
    )
    captures = admit(raw, job, template)
    assert captures["capture"]["sha256"] == digest(raw)
    assert captures["sentences"]["source:p0002.s01"]["status"] == "invalid"
    assert "needs a forbid" in captures["sentences"]["source:p0002.s01"]["error"]
    assert captures["sentences"]["source:p0002.s02"]["status"] == "interpreted"
    correction = packet(SOURCE, "source:p0002", focus=["source:p0002.s01"])
    assert correction["focus"] == ["source:p0002.s01"]


def test_ambiguous_and_unresolved_attachments_block_a_combination():
    anchors = sentences(SOURCE)
    choices = {
        "source:p0001.s01": Reading.model_validate(GRANT),
        "source:p0002.s01": Reading.model_validate(DENIAL | {"rules": DENIAL["rules"] * 2}),
        "source:p0002.s02": Reading.model_validate(EXCEPTION),
    }
    with pytest.raises(ValueError, match="exactly one rule"):
        compose(anchors, choices)
