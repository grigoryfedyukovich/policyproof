import hashlib
import json
from dataclasses import replace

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
    ("entries", "expected"),
    [
        ([{"version": VERSION, "date": "2023-10-24", "files": [ARTIFACT]}], "yes"),
        ([{"version": VERSION, "date": "2023-10-24", "files": ["linux-arm64-musl"]}], "no"),
        ([{"version": VERSION, "date": "2023-10-24"}], "unknown"),
        ([{"version": "v20.9.1", "files": [ARTIFACT]}], "unknown"),
    ],
)
def test_version_only_question_is_exact_before_release_row_is_fetched(entries, expected):
    query = node.ReleaseArtifact(VERSION, ARTIFACT, SCOPE)
    pending = query.unobserved()
    assert pending.subject == f"Node.js release {VERSION}" and pending.reply == "unknown"
    raw = json.dumps(entries).encode()
    fact = query.extract(raw, pending)
    assert fact == replace(pending, reply=expected, snapshot_sha256=hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError, match="enrolled release"):
        query.extract(raw, replace(pending, scope="a different capture"))


@pytest.mark.parametrize("alias", ["latest", "v20", "20.9.0", "v020.9.0", "v20.9.0-nightly"])
def test_version_only_query_rejects_aliases_and_nonstable_versions(alias):
    with pytest.raises(ValueError, match="exact stable"):
        node.ReleaseArtifact(alias, ARTIFACT, SCOPE)


@pytest.mark.parametrize("present", [True, False])
def test_release_manifest_matches_only_the_complete_exact_filename(present):
    filename = f"node-{VERSION}-darwin-arm64.tar.xz"
    query = node.ReleaseFile.from_url(f"https://nodejs.org/dist/{VERSION}/{filename}", scope=SCOPE)
    assert query.manifest_url == f"https://nodejs.org/dist/{VERSION}/SHASUMS256.txt"
    sha = "e" * 64
    files = [f"node-{VERSION}.tar.gz", f"node-{VERSION}-darwin-arm64.tar.gz", "win-arm64/node.exe"]
    if present:
        files.insert(1, filename)
    raw = "".join(f"{sha}  {name}\n" for name in files).encode()
    pending = query.unobserved()
    assert query.extract(raw, pending) == replace(
        pending, snapshot_sha256=hashlib.sha256(raw).hexdigest(), reply="yes" if present else "no"
    )
    with pytest.raises(ValueError, match="enrolled"):
        query.extract(raw, replace(pending, scope="different capture"))


@pytest.mark.parametrize(
    "bad",
    [
        b"not a manifest\n",
        b"e" * 64 + b"  node-v20.8.0.tar.gz\n",
        b"e" * 64 + b"  node-v20.9.0-darwin-arm64.tar.xz\n",
        b"e" * 64 + b"  node-v20.9.0.tar.gz",
        b"e" * 64 + b"  ../node-v20.9.0.tar.gz\n",
        (b"e" * 64 + b"  node-v20.9.0.tar.gz\n") * 2,
    ],
)
def test_file_lookup_rejects_unusable_or_wrong_release_manifest(bad):
    query = node.ReleaseFile(VERSION, "win-arm64/node.exe", SCOPE)
    with pytest.raises(ValueError, match="checksum"):
        query.extract(bad, query.unobserved())


@pytest.mark.parametrize(
    "url",
    [
        "https://nodejs.org.example/dist/v20.9.0/file",
        "https://nodejs.org/dist/latest/file",
        "https://nodejs.org/dist/v20.9.0/../file",
        "https://nodejs.org/dist/v20.9.0/file?download=1",
        "https://nodejs.org/dist/v20.9.0/node-v20.8.0-darwin-arm64.tar.xz",
    ],
)
def test_file_lookup_requires_an_exact_official_stable_artifact_url(url):
    with pytest.raises(ValueError):
        node.ReleaseFile.from_url(url, scope=SCOPE)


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
