"""Draft and test-merge facts from one pinned GitHub pull request response."""

from __future__ import annotations

import re

from bench.answer_specific_catalogue_records import CatalogueFact, load_json
from bench.answer_specific_policy_qa_v1 import FactReply

_OWNER = re.compile(r"[A-Za-z0-9-]+")
_REPO = re.compile(r"[A-Za-z0-9_.-]+")
_COMMIT = re.compile(r"[0-9a-f]{40}")


def _object(value: object, field: str) -> dict[str, object]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"GitHub pull request {field} must be an object or null")
    return value


def _matches(value: object, expected: str | int, field: str) -> bool:
    if value is None:
        return False
    if type(value) is not type(expected) or value != expected:
        raise ValueError(f"GitHub pull request {field} does not match the exact identity")
    return True


def _boolean(value: object, field: str, *, yes_when: bool) -> FactReply:
    if value is None:
        return "unknown"
    if type(value) is not bool:
        raise ValueError(f"GitHub pull request {field} must be a boolean or null")
    return "yes" if value is yes_when else "no"


def pull_request_facts(
    raw: bytes,
    *,
    snapshot_sha256: str,
    source_url: str,
    owner: str,
    repo: str,
    number: int,
    head_sha: str,
    base_sha: str,
    scope: str,
) -> tuple[CatalogueFact, CatalogueFact]:
    """Read draft status and the reported test merge result for exact PR revisions."""
    if (
        not isinstance(owner, str)
        or _OWNER.fullmatch(owner) is None
        or not isinstance(repo, str)
        or _REPO.fullmatch(repo) is None
        or repo in {".", ".."}
        or type(number) is not int
        or number < 1
    ):
        raise ValueError(
            "GitHub lookup requires an exact owner, repository and pull request number"
        )
    if any(
        not isinstance(sha, str) or _COMMIT.fullmatch(sha) is None for sha in (head_sha, base_sha)
    ):
        raise ValueError("GitHub lookup requires exact head and base commit IDs")
    if not isinstance(scope, str) or not scope or scope != scope.strip():
        raise ValueError("GitHub lookup requires an exact snapshot scope")

    repository = f"{owner}/{repo}"
    route = f"https://api.github.com/repos/{repository}/pulls/{number}"
    if not isinstance(source_url, str) or source_url != route:
        raise ValueError("GitHub source must be the exact canonical pull request API route")
    payload = load_json(raw, snapshot_sha256)
    if not isinstance(payload, dict):
        raise ValueError("GitHub pull request detail must be an object")

    head = _object(payload.get("head"), "head")
    base = _object(payload.get("base"), "base")
    base_repository = _object(base.get("repo"), "base repository")
    identified = all(
        (
            _matches(payload.get("url"), route, "API route"),
            _matches(payload.get("number"), number, "number"),
            _matches(base_repository.get("full_name"), repository, "base repository"),
            _matches(head.get("sha"), head_sha, "head commit"),
            _matches(base.get("sha"), base_sha, "base commit"),
        )
    )
    draft = _boolean(payload.get("draft"), "draft", yes_when=True)
    # GitHub may return null while it computes the test merge. This field says
    # only what that test reported for the captured head and base.
    test_merge_fails = _boolean(payload.get("mergeable"), "mergeable", yes_when=False)

    pull = f"{repository}#{number}"
    subject = f"{pull} at head {head_sha} and base {base_sha}"
    kind = "GitHub pull request detail"
    return (
        CatalogueFact(
            kind,
            subject,
            "draft",
            scope,
            f"Was pull request {pull} recorded as a draft in the GitHub snapshot?",
            snapshot_sha256,
            draft if identified else "unknown",
        ),
        CatalogueFact(
            kind,
            subject,
            "test_merge_fails",
            scope,
            f"Did the GitHub snapshot report that the test merge failed for pull request {pull}?",
            snapshot_sha256,
            test_merge_fails if identified else "unknown",
        ),
    )
