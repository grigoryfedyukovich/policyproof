"""Source-bound extraction of simple account activity requirements."""

import hashlib
import json
import subprocess
import sys

import pytest

from bench.policy_disagreement import r834_activity_extractor as extractor


def _expected(source, phrase, action, suspended):
    return {
        "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "grants": [
            {
                "sentence_id": "source:p0001.s01",
                "phrase": phrase,
                "action": action,
                "suspended": suspended,
            }
        ],
    }


@pytest.mark.parametrize(
    ("source", "phrase", "action", "suspended"),
    [
        (
            "The requester may read records when the requester's account is suspended.",
            "The requester may read records when the requester's account is suspended.",
            "read",
            True,
        ),
        (
            "The requester may read records when their account is suspended.",
            "The requester may read records when their account is suspended.",
            "read",
            True,
        ),
        (
            "The requester may read records when the requester's account is not suspended.",
            "The requester may read records when the requester's account is not suspended.",
            "read",
            False,
        ),
        (
            "The requester may read records when the requester is suspended.",
            "The requester may read records when the requester is suspended.",
            "read",
            True,
        ),
        (
            "The requester may read or edit records when the requester's account is suspended.",
            "The requester may read or edit records when the requester's account is suspended.",
            "any",
            True,
        ),
        (
            "The requester may read records through the named route when the requester's account is suspended.",
            "The requester may read records through the named route when the requester's account is suspended.",
            "read",
            True,
        ),
        (
            "The requester whose accounts are not suspended may read records.",
            "The requester whose accounts are not suspended may read records.",
            "read",
            False,
        ),
        (
            "Members may read records only while their accounts are suspended.",
            "Members may read records only while their accounts are suspended.",
            "read",
            True,
        ),
        (
            "A suspended nonowner may edit an unrestricted draft when temporary approval is present.",
            "A suspended nonowner may edit an unrestricted draft when temporary approval is present.",
            "edit",
            True,
        ),
        (
            "Owners may edit restricted records under the owner grant while they are active.",
            "Owners may edit restricted records under the owner grant while they are active.",
            "edit",
            False,
        ),
    ],
)
def test_extracts_explicit_and_simple_terminal_account_status(source, phrase, action, suspended):
    assert extractor.extract(source) == _expected(source, phrase, action, suspended)


@pytest.mark.parametrize(
    "source",
    [
        # The owner is not necessarily the requester.
        "The owner may read records when the account is suspended.",
        "The owner may read records when the owner's account is suspended, but the requester is active.",
        "Nonowner members may read records while the owner is suspended.",
        "Members may read records about owners when they are suspended.",
        "Owners may edit restricted records under the owner's grant while they are active.",
        "Members may edit records about owners under the review grant while they are suspended.",
        # Another actor and another human antecedent make the possessive unclear.
        "The approver may read records when the requester's account is suspended.",
        "The requester may read records after the approver confirms their account is suspended.",
        # A subject relative binds to its requester; an object relative does not.
        "The requester may read records for users whose accounts are not suspended.",
        # Unsupported or competing predicates and status claims.
        "The requester may read records and approve transfers when the requester's account is suspended.",
        "The requester may not read records when the requester's account is suspended.",
        "The requester may read records when the requester's account is suspended and active.",
        "The requester may read records when the requester's account is suspended, but their account is not suspended.",
        "The requester may read records when the approver's account is suspended.",
        "The requester may read records when the requester is suspended and their account is active.",
    ],
)
def test_unsupported_or_ambiguous_activity_abstains(source):
    result = extractor.extract(source)
    assert result["source_sha256"] == hashlib.sha256(source.encode("utf-8")).hexdigest()
    assert result["grants"] == []


def test_independent_approvals_produce_separate_source_bound_grants():
    source = (
        "The requester may read records when the requester's account is suspended. "
        "The requester may edit files when the requester's account is not suspended."
    )
    result = extractor.extract(source)
    assert result["source_sha256"] == hashlib.sha256(source.encode("utf-8")).hexdigest()
    assert result["grants"] == [
        {
            "sentence_id": "source:p0001.s01",
            "phrase": "The requester may read records when the requester's account is suspended.",
            "action": "read",
            "suspended": True,
        },
        {
            "sentence_id": "source:p0001.s02",
            "phrase": "The requester may edit files when the requester's account is not suspended.",
            "action": "edit",
            "suspended": False,
        },
    ]


def test_cli_prints_same_source_bound_manifest(tmp_path):
    source = "The requester may read records when the requester's account is suspended."
    policy = tmp_path / "POLICY.txt"
    policy.write_text(source, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "bench.policy_disagreement.r834_activity_extractor", str(policy)],
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(result.stdout) == extractor.extract(source)
