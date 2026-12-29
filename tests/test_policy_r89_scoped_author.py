from copy import deepcopy

import pytest
from app.dsl.ast import Expr

from bench.policy_disagreement import r89_scoped_author as author
from bench.policy_disagreement.study import read, stable, write
from bench.policy_disagreement.witness import cedar_domain

SOURCE = (
    "Members may read or edit unrestricted documents. Owners may edit any document. "
    "Approval clears the restriction only for member reads. Suspension denies all access."
)


def condition(action, terms, *sentences):
    return {"action": action, "terms": terms, "sentence_ids": list(sentences)}


def fixture():
    issued = author.packet(SOURCE, "fixture")
    member, owner, approval, suspension = issued["source_sentences"]
    body = {
        "author": issued["author"],
        "packet_sha256": issued["packet_sha256"],
        "status": "translated",
        "note": "Source fixture.",
        "reading": {
            "name": "member and owner routes",
            "grants": [
                {"key": "member_read", "when": condition("read", {"member": True}, member)},
                {"key": "member_edit", "when": condition("edit", {"member": True}, member)},
                {"key": "owner_edit", "when": condition("edit", {"owner": True}, owner)},
            ],
            "barriers": [
                {
                    "key": "restricted_read",
                    "when": condition("read", {"restricted": True}, member),
                    "scope": {
                        "kind": "grants",
                        "grant_keys": ["member_read"],
                        "sentence_ids": [approval],
                    },
                    "clearances": [condition("read", {"approved": True}, approval)],
                },
                {
                    "key": "restricted_edit",
                    "when": condition("edit", {"restricted": True}, member),
                    "scope": {
                        "kind": "grants",
                        "grant_keys": ["member_edit"],
                        "sentence_ids": [member],
                    },
                    "clearances": [],
                },
                {
                    "key": "suspension",
                    "when": condition("any", {"suspended": True}, suspension),
                    "scope": {"kind": "global", "sentence_ids": [suspension]},
                    "clearances": [],
                },
            ],
            "context": {},
            "unresolved": {},
        },
    }
    return issued, body


def test_compiler_preserves_independent_routes_and_global_denials_on_all_profiles():
    issued, body = fixture()
    result = author.admit(stable(body), issued)
    assert result["status"] == "accepted" and result["findings"] == []
    core = cedar_domain()
    actual = core.table(Expr.model_validate(result["formula"]))
    expected = []
    for row in core.rows:
        member, owner, restriction, suspended, edit, approval = row.values()
        allow = (
            (owner or (member and not restriction))
            if edit
            else (member and (not restriction or approval))
        )
        expected.append(not suspended and allow)
    assert actual == tuple(expected)
    (check,) = result["clearance_checks"]
    assert check["status"] == "eligible_grant"
    assert len(check["decision_effect_profiles"]) == 2
    assert all(
        not core.rows[i]["edit"] and not core.rows[i]["suspended"]
        for i in check["decision_effect_profiles"]
    )
    (sentence,) = check["sentence_ids"]["clearance"]
    span = result["source_spans"][sentence]
    assert SOURCE[span["start"] : span["end"]].startswith("Approval clears")


def test_duplicated_prerequisite_flags_an_unreachable_clearance():
    issued, body = fixture()
    body["reading"]["grants"][0]["when"]["terms"]["restricted"] = False
    result = author.admit(stable(body), issued)
    assert result["status"] == "flagged" and "formula" not in result
    assert result["findings"] == [
        {
            "code": "clearance_has_no_eligible_grant",
            "barrier": "restricted_read",
            "clearance_index": 0,
        }
    ]
    (check,) = result["clearance_checks"]
    assert check["decision_effect_profiles"] == []
    assert check["witness"]["unmet_grant_terms"] == {"member_read": {"restricted": False}}
    Expr.model_validate(result["unchecked"]["formula"])


def test_a_second_barrier_can_make_an_eligible_clearance_ineffective():
    issued, body = fixture()
    read_barrier = body["reading"]["barriers"][0]
    independent = deepcopy(read_barrier) | {"key": "independent_block", "clearances": []}
    body["reading"]["barriers"].append(independent)
    result = author.admit(stable(body), issued)
    (check,) = result["clearance_checks"]
    assert check["status"] == "eligible_grant" and check["decision_effect_profiles"] == []


def test_a_clearance_cue_cited_as_context_is_still_flagged():
    issued, body = fixture()
    clearance = body["reading"]["barriers"][0]["clearances"].pop()
    cue = clearance["sentence_ids"][0]
    body["reading"]["context"][cue] = {
        "rule_keys": ["restricted_read"],
        "reason": "Explains the restriction.",
    }
    result = author.admit(stable(body), issued)
    assert result["status"] == "flagged"
    assert result["findings"] == [{"code": "unlinked_clearance_cue", "sentences": [cue]}]


@pytest.mark.parametrize("scope", [[], ["missing"], ["member_read", "member_read"]])
def test_scope_requires_distinct_declared_grants(scope):
    issued, body = fixture()
    body["reading"]["barriers"][0]["scope"]["grant_keys"] = scope
    with pytest.raises(ValueError):
        author.admit(stable(body), issued)


def test_missing_coverage_and_unresolved_evidence_are_preserved():
    issued, body = fixture()
    owner = list(issued["source_sentences"])[1]
    body["reading"]["grants"].pop(2)
    with pytest.raises(ValueError, match="unaccounted source sentences"):
        author.admit(stable(body), issued)
    body["reading"]["unresolved"][owner] = "Unclear scope."
    result = author.admit(stable(body), issued)
    assert result["status"] == "flagged"
    assert result["findings"] == [{"code": "unresolved_source", "sentences": [owner]}]


def test_binding_abstention_and_cli(tmp_path, monkeypatch):
    issued, body = fixture()
    wrong = body | {"author": "another-author"}
    with pytest.raises(ValueError, match="does not bind"):
        author.admit(stable(wrong), issued)
    with pytest.raises(ValueError, match="not canonical"):
        author.admit(stable(body), issued | {"instructions": "changed"})
    abstention = {key: value for key, value in body.items() if key != "reading"} | {
        "status": "abstain"
    }
    assert author.admit(stable(abstention), issued)["status"] == "abstain"

    source, packet_path, reply_path, receipt_path = (
        tmp_path / name for name in ("source", "packet", "reply", "receipt")
    )
    source.write_text(SOURCE, encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["author", "packet", str(source), "fixture", str(packet_path)])
    author.main()
    assert read(packet_path) == issued
    write(reply_path, body)
    monkeypatch.setattr(
        "sys.argv", ["author", "admit", *map(str, (packet_path, reply_path, receipt_path))]
    )
    author.main()
    assert read(receipt_path)["status"] == "accepted"
