from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_scope as scope
from bench.policy_disagreement.witness import cedar_domain

SOURCE = (
    "An active nonowner member has an editing grant. "
    "An active nonmember owner has a reading grant. "
    "Document restriction blocks both routes. "
    "Temporary approval lifts the restriction for editing only. "
    "A member who owns the document may independently read it."
)


def fixture(source=SOURCE):
    edit, read, denial, waiver, extra = reader.sentence_inventory(source)
    return targets.SourceFrame.model_validate(
        {
            "grants": [
                {
                    "key": "edit",
                    "when": {
                        "action": "edit",
                        "terms": {"owner": False, "member": True, "suspended": False},
                        "sentence_ids": [edit],
                    },
                },
                {
                    "key": "read",
                    "when": {
                        "action": "read",
                        "terms": {"owner": True, "member": False, "suspended": False},
                        "sentence_ids": [read],
                    },
                },
                {
                    "key": "extra",
                    "when": {
                        "action": "read",
                        "terms": {"owner": True, "member": True},
                        "sentence_ids": [extra],
                    },
                },
            ],
            "barriers": [
                {
                    "key": "restriction",
                    "when": {
                        "action": "any",
                        "terms": {"restricted": True},
                        "sentence_ids": [denial],
                    },
                    "scope": {"kind": "reference", "reference": "both"},
                }
            ],
            "waivers": [
                {
                    "reference": "restriction",
                    "when": {
                        "action": "edit",
                        "terms": {"approved": True},
                        "sentence_ids": [waiver],
                    },
                }
            ],
            "references": {"both": {"kind": "grant", "sentence_ids": [denial]}},
        }
    )


def test_both_grants_share_restriction_and_only_one_action_is_waived():
    receipt, _ = scope.recover(SOURCE, fixture())
    (decisions,) = receipt["enumeration"]["alternatives"]
    assert receipt["changes"][0]["operation"] == "bind_both_preceding_grants"
    for row, vote in zip(cedar_domain().rows, decisions, strict=True):
        allowed = (
            row["member"]
            and not row["owner"]
            and not row["suspended"]
            and (not row["restricted"] or row["approved"])
            if row["edit"]
            else row["owner"]
            and (row["member"] or (not row["suspended"] and not row["restricted"]))
        )
        assert (vote == "1") == allowed


def test_group_recovery_requires_literal_plural_and_both_explicit_grants():
    for source in (
        SOURCE.replace("both routes", "the route"),
        SOURCE.replace(
            "An active nonmember owner has a reading grant",
            "Access depends on an additional condition",
        ),
    ):
        receipt, _ = scope.recover(source, fixture(source))
        assert all(row["operation"] != "bind_both_preceding_grants" for row in receipt["changes"])
        assert len(receipt["enumeration"]["alternatives"]) > 1


def test_unresolved_alias_requires_one_explicit_literal_citation():
    source = "Members may edit restricted documents. The restricted editing grant is unavailable during suspension."
    grant, clause = reader.sentence_inventory(source)
    draft = {
        "grants": [
            {
                "key": "edit",
                "when": {
                    "action": "edit",
                    "terms": {"member": True, "restricted": True},
                    "sentence_ids": [grant],
                },
            }
        ],
        "barriers": [],
        "waivers": [],
        "references": {},
        "unresolved": {"suspension_target": f"The target identity is unclear. ({clause})"},
    }
    receipt, _ = scope.recover(source, targets.SourceFrame.model_validate(draft))
    assert receipt["enumeration"]["status"] == "complete"
    assert [row["operation"] for row in receipt["changes"]] == [
        "bind_unresolved_to_literal_citation",
        "literal_grant_suspension",
    ]
    draft["unresolved"]["suspension_target"] = f"The target may relate to {grant}. ({clause})"
    receipt, _ = scope.recover(source, targets.SourceFrame.model_validate(draft))
    assert receipt["enumeration"]["status"] == "invalid_frame"
