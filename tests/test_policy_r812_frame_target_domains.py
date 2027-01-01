import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as legacy
from bench.policy_disagreement import r812_frame_target_domains as domains
from bench.policy_disagreement.witness import cedar_domain

SCOPES = (
    "Members may edit documents. "
    "Owners may edit documents. "
    "Nonmember nonowners may edit documents. "
    "Suspension blocks the member and owner editing grants. "
    "Lack of approval blocks the same two editing grants."
)

WAIVERS = (
    "Owners may edit documents. "
    "Suspension blocks editing. "
    "Lack of membership blocks editing. "
    "Unrestricted documents block editing. "
    "Approval lifts the suspension and membership restrictions."
)


def condition(sentence_id, **terms):
    return {"action": "edit", "terms": terms, "sentence_ids": [sentence_id]}


def scope_frame():
    member, owner, visitors, suspension, approval = reader.sentence_inventory(SCOPES)
    return {
        "grants": [
            {"key": "member", "when": condition(member, member=True)},
            {"key": "owner", "when": condition(owner, owner=True)},
            {"key": "visitors", "when": condition(visitors, member=False, owner=False)},
        ],
        "barriers": [
            {
                "key": "suspension",
                "when": condition(suspension, suspended=True),
                "scope": {"kind": "reference", "reference": "group"},
            },
            {
                "key": "approval",
                "when": condition(approval, approved=False),
                "scope": {"kind": "reference", "reference": "group"},
            },
        ],
        "waivers": [],
        "references": {"group": {"kind": "grant", "sentence_ids": [suspension, approval]}},
    }


def waiver_frame():
    grant, suspension, member, document, waiver = reader.sentence_inventory(WAIVERS)
    return {
        "grants": [{"key": "owner", "when": condition(grant, owner=True)}],
        "barriers": [
            {
                "key": key,
                "when": condition(sentence, **terms),
                "scope": {"kind": "global", "sentence_ids": [sentence]},
            }
            for key, sentence, terms in (
                ("suspension", suspension, {"suspended": True}),
                ("membership", member, {"member": False}),
                ("document", document, {"restricted": False}),
            )
        ],
        "waivers": [{"when": condition(waiver, approved=True), "reference": "clearance"}],
        "references": {"clearance": {"kind": "barrier", "sentence_ids": [waiver]}},
    }


def enumerate_fixture(source, frame, pins, **limits):
    return domains.enumerate_readings(
        source, legacy.SourceFrame.model_validate(frame), pins, **limits
    )


def test_unpinned_frame_preserves_the_legacy_receipt():
    frame = legacy.SourceFrame.model_validate(scope_frame())
    assert domains.enumerate_readings(SCOPES, frame, {}) == legacy.enumerate_readings(SCOPES, frame)


def test_exact_group_is_one_binding_shared_by_both_restrictions():
    result = enumerate_fixture(SCOPES, scope_frame(), {"group": ("owner", "member")}, limit=1)
    assert result["status"] == "complete"
    assert result["searched"] == 1
    ((vector, alternative),) = result["alternatives"].items()
    (row,) = alternative["readings"]
    assert row["bindings"] == {"group": ("member", "owner")}
    for barrier in row["reading"]["barriers"]:
        assert barrier["scope"]["grant_keys"] == ["member", "owner"]
    expected = "".join(
        "1"
        if profile["edit"]
        and (
            not (profile["member"] or profile["owner"])
            or (not profile["suspended"] and profile["approved"])
        )
        else "0"
        for profile in cedar_domain().rows
    )
    assert vector == expected


def test_waiver_attaches_to_the_exact_group_without_clearing_the_document_rule():
    result = enumerate_fixture(
        WAIVERS, waiver_frame(), {"clearance": ("suspension", "membership")}, limit=1
    )
    assert result["status"] == "complete"
    assert result["searched"] == 1
    (alternative,) = result["alternatives"].values()
    (row,) = alternative["readings"]
    assert row["bindings"] == {"clearance": ("membership", "suspension")}
    barriers = row["reading"]["barriers"]
    assert all(len(barrier["clearances"]) == 1 for barrier in barriers[:2])
    assert not barriers[2]["clearances"]


@pytest.mark.parametrize("exclusion", ["typed", "source", "single"])
def test_contradictory_scope_group_is_held_without_trying_subsets(exclusion):
    frame = scope_frame()
    scope = frame["references"]["group"]
    proof = {"sentence_ids": scope["sentence_ids"], "reason": "Scope evidence."}
    if exclusion == "typed":
        frame["grants"][1]["when"]["action"] = "read"
    elif exclusion == "source":
        scope["excludes"] = {"owner": proof}
    else:
        scope["single_target"] = proof
    result = enumerate_fixture(SCOPES, frame, {"group": ("member", "owner")})
    assert result["status"] == "empty"
    assert result["searched"] == 0
    assert not result["alternatives"]


def test_waiver_group_with_one_disjoint_barrier_is_held_as_a_whole():
    frame = waiver_frame()
    frame["barriers"][1]["when"]["terms"]["approved"] = False
    result = enumerate_fixture(WAIVERS, frame, {"clearance": ("suspension", "membership")})
    assert result["status"] == "empty"
    assert result["searched"] == 1
    assert not result["alternatives"]
    (failed,) = result["incompatible_assignments"]
    assert failed["bindings"] == {"clearance": ("membership", "suspension")}
    assert {row["target"] for row in failed["reasons"]} == {"membership"}


def test_other_references_still_consume_the_search_budget():
    frame = scope_frame()
    scope = frame["references"]["group"]
    frame["references"]["other"] = {"kind": "grant", "sentence_ids": scope["sentence_ids"]}
    frame["barriers"][1]["scope"]["reference"] = "other"
    result = enumerate_fixture(SCOPES, frame, {"group": ("member", "owner")}, limit=1)
    assert result["status"] == "truncated"
    assert result["searched"] == 1
    (alternative,) = result["alternatives"].values()
    (row,) = alternative["readings"]
    assert row["bindings"]["group"] == ("member", "owner")


@pytest.mark.parametrize(
    "pins, error",
    [
        ({"missing": ("owner",)}, "unissued reference"),
        ({"group": ("suspension",)}, "unissued rule"),
        ({"group": (legacy.GLOBAL,)}, "unissued rule"),
        ({"group": ("member", "member")}, "distinct rules"),
        ({"group": ()}, "distinct rules"),
    ],
)
def test_invalid_exact_target_metadata_is_rejected(pins, error):
    with pytest.raises(ValueError, match=error):
        enumerate_fixture(SCOPES, scope_frame(), pins)
