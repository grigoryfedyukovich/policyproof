from copy import deepcopy

import pytest
from app.dsl.ast import Expr

from bench.policy_disagreement import r85_composed
from bench.policy_disagreement.study import digest, stable
from bench.policy_disagreement.witness import cedar_domain

SOURCE = (
    "Members may read or edit. Editing requires approval.\n\n"
    "Suspension prevents access unless the requester owns the document. "
    "Restricted documents require approval for either action."
)


def match(action, **fields):
    return {"action": action, "groups": [fields]}


def rules(*, grants=(), restrictions=()):
    return {"kind": "rules", "grants": list(grants), "restrictions": list(restrictions)}


def fixture():
    packet = r85_composed.packet(SOURCE, "fixture-author")
    focus = packet["focus"]
    meanings = dict(
        zip(
            focus,
            (
                rules(grants=(match("any", member=True),)),
                rules(
                    restrictions=(
                        {"when": match("edit"), "clearances": [match("edit", approved=True)]},
                    )
                ),
                rules(
                    restrictions=(
                        {
                            "when": match("any", suspended=True),
                            "clearances": [match("any", owner=True)],
                        },
                    )
                ),
                rules(
                    restrictions=(
                        {
                            "when": match("any", restricted=True),
                            "clearances": [match("any", approved=True)],
                        },
                    )
                ),
            ),
            strict=True,
        )
    )
    return packet, {
        "author": packet["author"],
        "status": "translated",
        "packet_sha256": digest(stable(packet)),
        "meanings": meanings,
    }


def test_host_preserves_both_actions_and_requires_every_applicable_clearance():
    packet, reply = fixture()
    admitted = r85_composed.admit(stable(reply), packet)
    domain = cedar_domain()
    expression = Expr.model_validate(admitted["formula"])
    expected = [
        row["member"]
        and (not row["edit"] or row["approved"])
        and (not row["suspended"] or row["owner"])
        and (not row["restricted"] or row["approved"])
        for row in domain.rows
    ]
    assert list(domain.table(expression)) == expected
    for item in admitted["provenance"]["rules"]:
        span = item["span"]
        assert SOURCE[span["start"] : span["end"]] == packet["source_sentences"][item["sentence"]]


def test_rejected_binding_and_incomplete_meaning_do_not_supply_a_partial_policy():
    packet, reply = fixture()
    with pytest.raises(ValueError, match="bind"):
        r85_composed.admit(stable(reply | {"packet_sha256": "a" * 64}), packet)
    del reply["meanings"][packet["focus"][2]]
    with pytest.raises(ValueError, match="every normative sentence"):
        r85_composed.admit(stable(reply), packet)


def test_clearance_requires_a_real_grant_and_links_cannot_form_cycles():
    packet, reply = fixture()
    first, second, *_ = packet["focus"]
    reply["meanings"][first] = rules(restrictions=({"when": match("any", member=False)},))
    answer = r85_composed.admit(stable(reply), packet)
    assert not any(cedar_domain().table(Expr.model_validate(answer["formula"])))
    reply["meanings"][first] = {
        "kind": "context",
        "linked_sentences": [second],
        "reason": "Context.",
    }
    linked = r85_composed.admit(stable(reply), packet)
    assert linked["provenance"]["context"][0]["links"] == [second]
    reply["meanings"][second] = {
        "kind": "context",
        "linked_sentences": [first],
        "reason": "Context.",
    }
    with pytest.raises(ValueError, match="directly"):
        r85_composed.admit(stable(reply), packet)


def test_bound_abstention_remains_distinct_from_invalid():
    packet, reply = fixture()
    reason = "The necessary contextual role is outside the vocabulary."
    candidate = deepcopy(reply)
    candidate.update(status="abstain", reason=reason)
    with pytest.raises(ValueError, match="no meanings"):
        r85_composed.admit(stable(candidate), packet)
    candidate["meanings"] = {}
    assert r85_composed.admit(stable(candidate), packet) == {"status": "abstain", "reason": reason}
