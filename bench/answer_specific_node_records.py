"""Primitive observations from a pinned Node.js release index."""

from __future__ import annotations

from datetime import date
from typing import TypeGuard

from bench.answer_specific_catalogue_records import CatalogueFact, load_json
from bench.answer_specific_policy_qa_v1 import FactReply

_KIND = "Node.js release index row"


def _label(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value) and value == value.strip()


def _select_release(
    raw: bytes, snapshot_sha256: str, version: str
) -> tuple[dict[str, object], str]:
    entries = load_json(raw, snapshot_sha256)
    if not isinstance(entries, list):
        raise ValueError("the Node.js release index must be an array")
    versions: set[str] = set()
    selected: dict[str, object] = {}
    for row in entries:
        if not isinstance(row, dict) or not _label(row.get("version")):
            raise ValueError("each Node.js release row must have an exact version")
        row_version = row["version"]
        if row_version in versions:
            raise ValueError(f"ambiguous Node.js release version {row_version!r}")
        versions.add(row_version)
        if row_version == version:
            selected = row

    subject = f"Node.js release {version}"
    if "date" in selected:
        release_date = selected["date"]
        if not _label(release_date) or date.fromisoformat(release_date).isoformat() != release_date:
            raise ValueError("expected an ISO calendar date in the Node.js release row")
        subject += f" dated {release_date}"
    return selected, subject


def _artifact_observations(
    selected: dict[str, object],
    *,
    version: str,
    subject: str,
    scope: str,
    snapshot_sha256: str,
    fields: tuple[tuple[str, str], ...],
) -> tuple[CatalogueFact, ...]:
    inventory: set[str] | None = None
    if "files" in selected:
        files = selected["files"]
        if not isinstance(files, list) or not all(_label(label) for label in files):
            raise ValueError("Node.js files must be an array of exact artifact labels")
        inventory = set(files)

    observations = []
    for artifact, field in fields:
        presence: FactReply = "unknown"
        if inventory is not None:
            presence = "yes" if artifact in inventory else "no"
        observations.append(
            CatalogueFact(
                kind=_KIND,
                subject=subject,
                field=field,
                scope=scope,
                question=f"Does {version}'s index row list artifact {artifact}?",
                snapshot_sha256=snapshot_sha256,
                reply=presence,
            )
        )
    return tuple(observations)


def release_facts(
    raw: bytes, *, snapshot_sha256: str, version: str, artifact: str, scope: str
) -> tuple[CatalogueFact, CatalogueFact]:
    """Check named LTS designation and artifact presence for one exact release."""
    if not all(_label(value) for value in (version, artifact, scope)):
        raise ValueError("an exact Node.js version, artifact label and scope are required")
    selected, subject = _select_release(raw, snapshot_sha256, version)

    lts: FactReply = "unknown"
    if "lts" in selected:
        designation = selected["lts"]
        if designation is False:
            lts = "no"
        elif _label(designation):
            lts = "yes"
        else:
            raise ValueError("Node.js lts must be false or a nonempty codename")

    (artifact_presence,) = _artifact_observations(
        selected,
        version=version,
        subject=subject,
        scope=scope,
        snapshot_sha256=snapshot_sha256,
        fields=((artifact, "artifact presence"),),
    )
    return (
        CatalogueFact(
            kind=_KIND,
            subject=subject,
            field="named LTS designation",
            scope=scope,
            question=f"Does {version}'s index row list an LTS codename?",
            snapshot_sha256=snapshot_sha256,
            reply=lts,
        ),
        artifact_presence,
    )


def artifact_facts(
    raw: bytes, *, snapshot_sha256: str, version: str, artifacts: tuple[str, ...], scope: str
) -> tuple[CatalogueFact, ...]:
    """Check each distinct label against one release's captured file list."""
    if not _label(version) or not _label(scope):
        raise ValueError("an exact Node.js version and scope are required")
    if not isinstance(artifacts, tuple) or not artifacts or not all(map(_label, artifacts)):
        raise ValueError("a tuple of exact Node.js artifact labels is required")
    if len(set(artifacts)) != len(artifacts):
        raise ValueError("duplicate requested Node.js artifact label")
    selected, subject = _select_release(raw, snapshot_sha256, version)
    return _artifact_observations(
        selected,
        version=version,
        subject=subject,
        scope=scope,
        snapshot_sha256=snapshot_sha256,
        fields=tuple((artifact, f"artifact {artifact}") for artifact in artifacts),
    )
