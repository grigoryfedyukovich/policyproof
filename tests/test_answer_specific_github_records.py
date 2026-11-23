"""GitHub facts require the exact pull request, revisions and captured fields."""

import hashlib
import json

import pytest

from bench.answer_specific_github_records import pull_request_facts

OWNER = "project-owner"
REPO = "project.repo"
NUMBER = 81
HEAD = "a" * 40
BASE = "b" * 40
URL = f"https://api.github.com/repos/{OWNER}/{REPO}/pulls/{NUMBER}"
SCOPE = "the GitHub pull request detail captured on 20 November 2026"


def snapshot(**changes):
    return json.dumps(
        {
            "url": URL,
            "number": NUMBER,
            "head": {"sha": HEAD, "repo": {"full_name": "contributor/project.repo"}},
            "base": {"sha": BASE, "repo": {"full_name": f"{OWNER}/{REPO}"}},
            "draft": False,
            "mergeable": True,
            **changes,
        }
    ).encode()


def facts(raw, **changes):
    selectors = {
        "snapshot_sha256": hashlib.sha256(raw).hexdigest(),
        "source_url": URL,
        "owner": OWNER,
        "repo": REPO,
        "number": NUMBER,
        "head_sha": HEAD,
        "base_sha": BASE,
        "scope": SCOPE,
    }
    return pull_request_facts(raw, **(selectors | changes))


def replies(raw, **changes):
    return tuple(fact.reply for fact in facts(raw, **changes))


@pytest.mark.parametrize(
    ("draft", "mergeable", "expected"),
    [
        (False, True, ("no", "no")),
        (True, True, ("yes", "no")),
        (False, False, ("no", "yes")),
        (True, False, ("yes", "yes")),
        (True, None, ("yes", "unknown")),
        (None, False, ("unknown", "yes")),
    ],
)
def test_draft_and_reported_test_merge_are_independent(draft, mergeable, expected):
    raw = snapshot(draft=draft, mergeable=mergeable, mergeable_state="blocked", merged=False)
    draft_fact, merge_fact = facts(raw)
    assert (draft_fact.reply, merge_fact.reply) == expected
    assert (draft_fact.field, merge_fact.field) == ("draft", "test_merge_fails")
    assert draft_fact.record_scope == merge_fact.record_scope
    for fact in (draft_fact, merge_fact):
        assert HEAD in fact.subject and BASE in fact.subject
        assert f"{OWNER}/{REPO}#{NUMBER}" in fact.question
        assert fact.scope == SCOPE
        assert fact.snapshot_sha256 == hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("field", ["draft", "mergeable"])
def test_missing_observation_leaves_the_other_field_available(field):
    payload = json.loads(snapshot())
    del payload[field]
    expected = ("unknown", "no") if field == "draft" else ("no", "unknown")
    assert replies(json.dumps(payload).encode()) == expected


@pytest.mark.parametrize(
    "changes",
    [
        {"url": None},
        {"number": None},
        {"head": None},
        {"head": {"repo": {"full_name": "contributor/project.repo"}}},
        {"base": None},
        {"base": {"repo": {"full_name": f"{OWNER}/{REPO}"}}},
        {"base": {"sha": BASE, "repo": None}},
        {"base": {"sha": BASE, "repo": {}}},
    ],
)
def test_partial_identity_withholds_both_fields(changes):
    assert replies(snapshot(**changes)) == ("unknown", "unknown")


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"url": URL + "0"}, "API route"),
        ({"url": URL.replace("api.github.com", "github.com")}, "API route"),
        ({"number": NUMBER + 1}, "number"),
        ({"number": str(NUMBER)}, "number"),
        ({"number": True}, "number"),
        ({"base": {"sha": BASE, "repo": {"full_name": f"other/{REPO}"}}}, "base repository"),
        ({"head": {"sha": "c" * 40}}, "head commit"),
        ({"base": {"sha": "c" * 40, "repo": {"full_name": f"{OWNER}/{REPO}"}}}, "base commit"),
        ({"head": None, "base": {"sha": "c" * 40}}, "base commit"),
        ({"head": []}, "head must be an object"),
        ({"base": "base"}, "base must be an object"),
        ({"base": {"sha": BASE, "repo": []}}, "base repository must be an object"),
        ({"draft": 1}, "draft must be a boolean"),
        ({"mergeable": "false"}, "mergeable must be a boolean"),
    ],
)
def test_conflicting_or_malformed_rehashed_response_is_rejected(changes, error):
    with pytest.raises(ValueError, match=error):
        facts(snapshot(**changes))


@pytest.mark.parametrize(
    "source",
    [
        URL.replace("https:", "http:"),
        URL.replace("api.github.com", "api.github.com.example"),
        URL.replace("api.github.com", "api.github.com:443"),
        URL.replace(f"/{NUMBER}", f"/0{NUMBER}"),
        URL.replace(f"/{OWNER}/", "/wrong-owner/"),
        URL + "/",
        URL + "?page=1",
        URL + "#detail",
    ],
)
def test_noncanonical_or_foreign_source_route_is_rejected(source):
    with pytest.raises(ValueError, match="canonical pull request API route"):
        facts(snapshot(), source_url=source)


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"owner": "project/owner"}, "exact owner"),
        ({"repo": ".."}, "exact owner"),
        ({"number": True}, "exact owner"),
        ({"head_sha": HEAD[:-1]}, "commit IDs"),
        ({"base_sha": BASE.upper()}, "commit IDs"),
        ({"scope": ""}, "snapshot scope"),
        ({"scope": " untrimmed"}, "snapshot scope"),
        ({"snapshot_sha256": "0" * 64}, "snapshot"),
    ],
)
def test_bad_selector_or_stale_pin_is_rejected(changes, error):
    with pytest.raises(ValueError, match=error):
        facts(snapshot(), **changes)


def test_snapshot_shapes_and_duplicate_fields_are_rejected():
    with pytest.raises(ValueError, match="detail must be an object"):
        facts(b"[]")
    with pytest.raises(ValueError, match="duplicate catalogue JSON key"):
        facts(b'{"mergeable": true, "mergeable": false}')


def test_another_head_base_or_scope_has_a_different_record_scope():
    original, _ = facts(snapshot())
    new_head, _ = facts(snapshot(head={"sha": "c" * 40}), head_sha="c" * 40)
    new_base, _ = facts(
        snapshot(base={"sha": "d" * 40, "repo": {"full_name": f"{OWNER}/{REPO}"}}),
        base_sha="d" * 40,
    )
    new_scope, _ = facts(snapshot(), scope="a different capture")
    assert len({fact.record_scope for fact in (original, new_head, new_base, new_scope)}) == 4
