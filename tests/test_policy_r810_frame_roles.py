from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_roles as roles
from bench.policy_disagreement.witness import cedar_domain


def condition(action, sentence, **terms):
    return {"action": action, "sentence_ids": [sentence], "terms": terms}


def grant(key, action, sentence, **terms):
    return {"key": key, "when": condition(action, sentence, **terms)}


def denial(key, action, sentence, scope=None, **terms):
    return {
        "key": key,
        "when": condition(action, sentence, **terms),
        "scope": scope or {"kind": "global", "sentence_ids": [sentence]},
    }


def evaluate(source, grants, barriers=(), waivers=(), references=None, unresolved=None):
    return roles.recover(
        source,
        targets.SourceFrame.model_validate(
            {
                "grants": grants,
                "barriers": barriers,
                "waivers": waivers,
                "references": references or {},
                "unresolved": unresolved or {},
            }
        ),
    )


def assert_vector(result, expected):
    assert result["enumeration"]["status"] == "complete"
    (vector,) = result["enumeration"]["alternatives"]
    assert vector == "".join("1" if expected(row) else "0" for row in cedar_domain().rows)


def test_grant_approval_cannot_clear_an_independent_suspension_denial():
    source = (
        "A nonmember with approval may edit a restricted document. "
        "Suspension overrides every grant."
    )
    approved, suspension = reader.sentence_inventory(source)
    result, frame = evaluate(
        source,
        [grant("edit", "edit", approved, member=False, restricted=True)],
        [denial("suspension", "any", suspension, suspended=True)],
        [
            {
                "reference": "waiver",
                "when": condition("edit", approved, member=False, restricted=True, approved=True),
            }
        ],
        {"waiver": {"kind": "barrier", "sentence_ids": [approved]}},
    )
    assert result["before"] == "complete"
    assert not frame.waivers
    assert_vector(
        result,
        lambda r: (
            r["edit"]
            and r["restricted"]
            and not r["member"]
            and r["approved"]
            and not r["suspended"]
        ),
    )


def test_local_suspension_corrects_globalization_and_keeps_both_targets():
    source = (
        "Members may read unrestricted documents. Owners may read unrestricted documents. "
        "The unrestricted reading grant is unavailable during suspension."
    )
    member, owner, suspension = reader.sentence_inventory(source)
    result, _ = evaluate(
        source,
        [
            grant("member", "read", member, member=True, restricted=False),
            grant("owner", "read", owner, owner=True, restricted=False),
        ],
        [denial("suspension", "read", suspension, suspended=True, restricted=False)],
    )
    assert result["before"] == "complete"
    assert result["enumeration"]["status"] == "complete"
    bindings = {
        tuple(next(iter(row["bindings"].values())))
        for entry in result["enumeration"]["alternatives"].values()
        for row in entry["readings"]
    }
    assert bindings == {("owner",), ("member",)}


def test_verified_approval_note_keeps_independent_denial_in_force():
    source = "Owners may edit documents. Editing does not require temporary approval. Suspension overrides every grant."
    act, note, suspension = reader.sentence_inventory(source)
    result, _ = evaluate(
        source,
        [grant("owner", "edit", act, owner=True)],
        [denial("suspension", "any", suspension, suspended=True)],
        unresolved={note: "Possible clearance target is unclear"},
    )
    assert_vector(result, lambda r: r["owner"] and r["edit"] and not r["suspended"])


def test_constructs_omitted_document_barrier_from_clear_source_relation():
    source = (
        "An active member may edit an unrestricted document. "
        "Temporary approval clears the editing restriction only if the member owns that document. "
        "Owners may read restricted documents."
    )
    act, approval, read = reader.sentence_inventory(source)
    result, _ = evaluate(
        source,
        [
            grant("edit", "edit", act, member=True, suspended=False, restricted=False),
            grant("read", "read", read, owner=True, restricted=True),
        ],
        waivers=[
            {"reference": "doc", "when": condition("edit", approval, approved=True, owner=True)}
        ],
        references={"doc": {"kind": "barrier", "sentence_ids": [approval]}},
    )
    assert result["before"] == "empty"
    assert_vector(
        result,
        lambda r: (
            r["member"]
            and not r["suspended"]
            and (not r["restricted"] or r["approved"] and r["owner"])
            if r["edit"]
            else r["owner"] and r["restricted"]
        ),
    )


def plural_case(restriction):
    source = (
        "An active nonowner member has an editing grant. An active nonmember owner has a reading grant. "
        f"{restriction} Approval clears the restriction for editing only. "
        "Member-owners may independently read restricted documents."
    )
    edit, read, block, approval, other = reader.sentence_inventory(source)
    return evaluate(
        source,
        [
            grant("edit", "edit", edit, member=True, owner=False, suspended=False),
            grant("read", "read", read, member=False, owner=True, suspended=False),
            grant("other", "read", other, member=True, owner=True, restricted=True),
        ],
        [
            denial(
                "restriction",
                "any",
                block,
                restricted=True,
                scope={"kind": "reference", "reference": "both"},
            )
        ],
        [{"reference": "clearance", "when": condition("edit", approval, approved=True)}],
        {
            "both": {
                "kind": "grant",
                "sentence_ids": [block],
                "single_target": {"sentence_ids": [block], "reason": "submitted single target"},
            },
            "clearance": {"kind": "barrier", "sentence_ids": [approval]},
        },
    )


def test_complete_plural_frame_is_rebound_or_held():
    result, _ = plural_case("Document restriction blocks both grants.")
    assert result["before"] == "complete"
    assert [row["operation"] for row in result["changes"]] == ["bind_both_preceding_grants"]
    assert_vector(
        result,
        lambda r: (
            r["member"]
            and not r["owner"]
            and not r["suspended"]
            and (not r["restricted"] or r["approved"])
            if r["edit"]
            else r["owner"]
            and (r["restricted"] if r["member"] else not r["restricted"] and not r["suspended"])
        ),
    )
    held, _ = plural_case("Neither of those permissions survives a restricted document.")
    assert held["enumeration"]["status"] == "source_conflict"
    assert held["enumeration"]["provisional_status"] == "complete"
    assert held["source_issues"][0]["operation"] == "plural_scope_conflict"
