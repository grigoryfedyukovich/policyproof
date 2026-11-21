import hashlib
import json

import pytest

from bench import answer_specific_node_records as node
from bench.answer_specific_node_records import artifact_facts, release_facts

VERSION = "v20.9.0"
ARTIFACT = "linux-arm64"
SCOPE = "the captured Node.js release index"


def _read(entries, *, version=VERSION, artifact=ARTIFACT):
    raw = json.dumps(entries).encode()
    return release_facts(
        raw,
        snapshot_sha256=hashlib.sha256(raw).hexdigest(),
        version=version,
        artifact=artifact,
        scope=SCOPE,
    )


def test_exact_release_checks_named_designation_and_artifact_with_pinned_identity():
    raw = b"""[
        {"version":"v20.8.1", "lts":false, "files":["win-x64-zip"]},
        {"version":"v20.9.0", "date":"2023-10-24", "lts":"Iron", "files":["linux-arm64"]}
    ]"""
    digest = hashlib.sha256(raw).hexdigest()
    lts, artifact = release_facts(
        raw, snapshot_sha256=digest, version=VERSION, artifact=ARTIFACT, scope=SCOPE
    )

    for fact in (lts, artifact):
        assert fact.kind == "Node.js release index row"
        assert fact.subject == f"Node.js release {VERSION} dated 2023-10-24"
        assert fact.scope == SCOPE
        assert fact.snapshot_sha256 == digest
    assert (lts.field, lts.question, lts.reply) == (
        "named LTS designation",
        f"Does {VERSION}'s index row list an LTS codename?",
        "yes",
    )
    assert (artifact.field, artifact.question, artifact.reply) == (
        "artifact presence",
        f"Does {VERSION}'s index row list artifact {ARTIFACT}?",
        "yes",
    )


@pytest.mark.parametrize(
    ("values", "replies"),
    [
        ({"lts": False, "files": []}, ("no", "no")),
        ({"lts": False}, ("no", "unknown")),
        ({"files": [ARTIFACT]}, ("unknown", "yes")),
        ({"lts": "Iron", "files": ["linux-arm64-musl", "LINUX-ARM64"]}, ("yes", "no")),
        ({}, ("unknown", "unknown")),
    ],
)
def test_distinguishes_explicit_negative_from_missing_field(values, replies):
    result = _read([{"version": VERSION, **values}])
    assert tuple(fact.reply for fact in result) == replies


def test_missing_release_does_not_inherit_other_releases_fields():
    result = _read(
        [{"version": "v20.9.0-alpha", "lts": "Iron", "files": [ARTIFACT]}],
    )
    assert tuple(fact.reply for fact in result) == ("unknown", "unknown")
    assert {fact.subject for fact in result} == {f"Node.js release {VERSION}"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("lts", None),
        ("lts", True),
        ("lts", 0),
        ("lts", ""),
        ("lts", " Iron "),
        ("files", None),
        ("files", ARTIFACT),
        ("files", [ARTIFACT, False]),
        ("files", [""]),
        ("date", 20231024),
        ("date", "20231024"),
    ],
)
def test_rejects_invalid_selected_field_types(field, value):
    with pytest.raises(ValueError, match=field):
        _read([{"version": VERSION, field: value}])


@pytest.mark.parametrize("entries", [{"version": VERSION}, [0], [{}], [{"version": False}]])
def test_rejects_invalid_index_shape_or_row_identity(entries):
    with pytest.raises(ValueError, match="Node.js release"):
        _read(entries)


def test_rejects_duplicate_release_id_even_if_rows_agree():
    with pytest.raises(ValueError, match=f"ambiguous Node.js release version {VERSION!r}"):
        _read([{"version": VERSION, "lts": False}, {"version": VERSION, "lts": False}])


def test_rejects_unpinned_snapshot():
    with pytest.raises(ValueError):
        release_facts(
            b"[]", snapshot_sha256="0" * 64, version=VERSION, artifact=ARTIFACT, scope=SCOPE
        )


def test_artifact_facts_parse_once_and_preserve_requested_order(monkeypatch):
    raw = b"""[
        {"version":"v20.8.1", "files":["osx-arm64-tar"]},
        {"version":"v20.9.0", "date":"2023-10-24", "files":["linux-arm64", "win-x64-zip"]}
    ]"""
    digest = hashlib.sha256(raw).hexdigest()
    artifacts = ("osx-arm64-tar", "win-x64-zip", "LINUX-ARM64", ARTIFACT)
    load_json = node.load_json
    parses = []

    def observe_parse(value, sha):
        parses.append((value, sha))
        return load_json(value, sha)

    monkeypatch.setattr(node, "load_json", observe_parse)
    facts = artifact_facts(
        raw, snapshot_sha256=digest, version=VERSION, artifacts=artifacts, scope=SCOPE
    )

    assert parses == [(raw, digest)]
    assert tuple(fact.reply for fact in facts) == ("no", "yes", "no", "yes")
    for label, fact in zip(artifacts, facts, strict=True):
        assert fact.identity() == {
            "kind": "Node.js release index row",
            "subject": f"Node.js release {VERSION} dated 2023-10-24",
            "field": f"artifact {label}",
            "scope": SCOPE,
        }
        assert fact.question == f"Does {VERSION}'s index row list artifact {label}?"
        assert fact.snapshot_sha256 == digest


@pytest.mark.parametrize(
    ("row", "expected"),
    [({}, "unknown"), ({"version": VERSION}, "unknown"), ({"version": VERSION, "files": []}, "no")],
)
def test_artifact_facts_distinguish_missing_inventory_from_closed_empty_list(row, expected):
    raw = json.dumps([row] if row else []).encode()
    facts = artifact_facts(
        raw,
        snapshot_sha256=hashlib.sha256(raw).hexdigest(),
        version=VERSION,
        artifacts=(ARTIFACT, "win-x64-zip"),
        scope=SCOPE,
    )
    assert tuple(fact.reply for fact in facts) == (expected, expected)


@pytest.mark.parametrize(
    "artifacts", [(), "linux-arm64", ([ARTIFACT],), ("",), (ARTIFACT, ARTIFACT)]
)
def test_artifact_facts_require_distinct_exact_labels(artifacts):
    raw = b"[]"
    with pytest.raises(ValueError, match="Node.js artifact label"):
        artifact_facts(
            raw,
            snapshot_sha256=hashlib.sha256(raw).hexdigest(),
            version=VERSION,
            artifacts=artifacts,
            scope=SCOPE,
        )
