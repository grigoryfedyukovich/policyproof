from bench.policy_disagreement.r8_clauses import Attachment, LocalRule, sentences
from bench.policy_disagreement.r8_synthesis import enumerate_family
from bench.policy_disagreement.r83_alternatives import (
    complete_literal_requirements,
    expand_family,
    forbid,
    match,
    reading,
)
from bench.policy_disagreement.witness import cedar_domain


def compose_fixture(source, interpretations):
    keys = [key for key, row in sentences(source).items() if not row.structural_note]
    return {
        key: {"status": "interpreted", "readings": [item.model_dump(mode="json")]}
        for key, item in zip(keys, interpretations, strict=True)
    }


def test_cited_exception_can_attach_to_the_adjacent_denial():
    source = (
        "Members may read.\n\n"
        "On restricted documents both member and owner are denied. "
        "The exception for reading by a member who owns the document requires approval."
    )
    interpretations = (
        reading("Grant.", LocalRule(effect="permit", when=match("read", {"member": True}))),
        reading("Denial.", forbid("any", ({"restricted": True, "owner": True, "member": True},))),
        reading(
            "Misattached condition.",
            attachments=(
                Attachment(
                    target_sentence="source:p0001.s01",
                    target_effect="permit",
                    target_action="read",
                    exception=match("read", {"owner": True, "member": True, "approved": False}),
                ),
            ),
        ),
    )
    domain = cedar_domain()
    archived = enumerate_family(source, compose_fixture(source, interpretations), domain)
    expanded, audit = expand_family(source, archived, domain)
    assert expanded["selected"] == archived["selected"]
    assert audit["added"] == {"source:p0002.s02": ["exception_targets_restriction"]}
    assert audit["new_behaviors"] == 1
    assert audit["witness"]["status"] == "distinguished"
    request = dict(
        member=True, owner=True, restricted=True, suspended=False, edit=False, approved=True
    )
    index = domain.rows.index(request)
    assert [candidate["vector"][index] for candidate in expanded["candidates"]] == ["0", "1"]


def test_scope_alternative_cannot_erase_the_old_behavior():
    source = (
        "Members may read. Suspension blocks all access except reading an unrestricted "
        "document by an approved requester."
    )
    original = (
        reading("Grant.", LocalRule(effect="permit", when=match("read", {"member": True}))),
        reading(
            "Excess scope.",
            forbid("any", ({},), (match("read", {"restricted": False, "approved": True}),)),
        ),
    )
    domain = cedar_domain()
    archived = enumerate_family(source, compose_fixture(source, original), domain)
    expanded, audit = expand_family(source, archived, domain)
    assert expanded["selected"] == archived["selected"]
    assert audit["added"] == {"source:p0001.s02": ["bound_suspension_override"]}
    assert audit["new_behaviors"] == 1


def test_literal_role_requirement_can_complete_a_timeout_without_inventing_a_grant():
    source = "Owners may read. A restricted document also requires member status for reading."
    domain = cedar_domain()
    initial = {
        "source:p0001.s01": {
            "status": "interpreted",
            "readings": [
                reading(
                    "Owner grant.", LocalRule(effect="permit", when=match("read", {"owner": True}))
                ).model_dump(mode="json")
            ],
        },
        "source:p0001.s02": {"status": "timeout"},
    }
    archived = enumerate_family(source, initial, domain)
    assert not archived["candidates"]
    completed, receipt = complete_literal_requirements(source, archived, domain)
    assert receipt == {"source:p0001.s02": "document_action_role_requirement"}
    assert len(completed["candidates"]) == 1
    assert completed["choices"]["source:p0001.s01"] == initial["source:p0001.s01"]
    for index, facts in enumerate(domain.rows):
        allow = (
            not facts["edit"] and facts["owner"] and (facts["member"] or not facts["restricted"])
        )
        assert (completed["selected"][index] == "1") is allow
