"""Primitive observations from a pinned Node.js release index."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import TypeGuard

from bench import answer_specific_experiment_io as io
from bench.answer_specific_catalogue_records import CatalogueFact, load_json
from bench.answer_specific_policy_qa_v1 import FactReply

_KIND = "Node.js release index row"
_RELEASE_VERSION = re.compile(r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
_ARTIFACT_LABEL = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_MANIFEST_NAME = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*")
_CHECKSUM_LINE = re.compile(r"[0-9a-f]{64} [ *]([^\r\n]+)")
_VERSIONED_FILE = re.compile(r"node-(v[0-9]+\.[0-9]+\.[0-9]+)(?=[.-])")
_DIST = "https://nodejs.org/dist/"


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


@dataclass(frozen=True)
class ReleaseArtifact:
    """An exact stable release and artifact named before the index is fetched."""

    version: str
    artifact: str
    scope: str

    def __post_init__(self) -> None:
        if not _label(self.version) or not _RELEASE_VERSION.fullmatch(self.version):
            raise ValueError("an exact stable Node.js release version is required")
        if not _label(self.artifact) or not _ARTIFACT_LABEL.fullmatch(self.artifact):
            raise ValueError("an exact Node.js index artifact label is required")
        if not _label(self.scope):
            raise ValueError("an explicit Node.js release scope is required")

    def _fact(self, pin: str, reply: FactReply) -> CatalogueFact:
        return CatalogueFact(
            kind=_KIND,
            subject=f"Node.js release {self.version}",
            field=f"artifact {self.artifact}",
            scope=self.scope,
            question=f"Does {self.version}'s index row list artifact {self.artifact}?",
            snapshot_sha256=pin,
            reply=reply,
        )

    def unobserved(self) -> CatalogueFact:
        marker = {
            "protocol": "answer-specific-node-unobserved-artifact-v1",
            "version": self.version,
            "artifact": self.artifact,
            "scope": self.scope,
        }
        return self._fact(io._digest(io._canonical(marker)), "unknown")

    def extract(self, raw: bytes, requested: CatalogueFact) -> CatalogueFact:
        if requested != self.unobserved():
            raise ValueError("request does not match the enrolled release and artifact")
        pin = io._digest(raw)
        selected, _ = _select_release(raw, pin, self.version)
        (observed,) = _artifact_observations(
            selected,
            version=self.version,
            subject=requested.subject,
            scope=self.scope,
            snapshot_sha256=pin,
            fields=((self.artifact, requested.field),),
        )
        return observed


def _manifest_name(name: str) -> bool:
    return _MANIFEST_NAME.fullmatch(name) is not None and not {".", ".."} & set(name.split("/"))


@dataclass(frozen=True)
class ReleaseFile:
    """One exact official filename whose presence can inform a larger question."""

    version: str
    filename: str
    scope: str

    def __post_init__(self) -> None:
        if not _label(self.version) or not _RELEASE_VERSION.fullmatch(self.version):
            raise ValueError("an exact stable Node.js release version is required")
        if (
            not _label(self.filename)
            or not _manifest_name(self.filename)
            or not self._matches_version(self.filename)
        ):
            raise ValueError("an exact filename from the named release is required")
        if not _label(self.scope):
            raise ValueError("an explicit Node.js release scope is required")

    @classmethod
    def from_url(cls, url: str, *, scope: str) -> ReleaseFile:
        if not isinstance(url, str) or not url.startswith(_DIST):
            raise ValueError("expected the exact official Node.js distribution URL")
        version, separator, filename = url[len(_DIST) :].partition("/")
        if not separator:
            raise ValueError("expected a version and exact file in the Node.js URL")
        return cls(version, filename, scope)

    def _matches_version(self, filename: str) -> bool:
        match = _VERSIONED_FILE.match(filename.rsplit("/", 1)[-1])
        return match is None or match[1] == self.version

    @property
    def manifest_url(self) -> str:
        return f"{_DIST}{self.version}/SHASUMS256.txt"

    def _fact(self, pin: str, reply: FactReply) -> CatalogueFact:
        return CatalogueFact(
            kind="Node.js release checksum manifest",
            subject=f"Node.js release {self.version}",
            field=f"file {self.filename}",
            scope=self.scope,
            question=f"Does the checksum manifest for {self.version} list {self.filename}?",
            snapshot_sha256=pin,
            reply=reply,
        )

    def unobserved(self) -> CatalogueFact:
        marker = {
            "protocol": "answer-specific-node-unobserved-file-v1",
            "url": f"{_DIST}{self.version}/{self.filename}",
            "scope": self.scope,
        }
        return self._fact(io._digest(io._canonical(marker)), "unknown")

    def extract(self, raw: bytes, requested: CatalogueFact) -> CatalogueFact:
        """Read a complete publisher response obtained from manifest_url."""
        if requested != self.unobserved():
            raise ValueError("request does not match the enrolled release filename")
        if not raw.endswith(b"\n"):
            raise ValueError("expected a complete checksum manifest")
        files = set()
        for line in raw.decode("ascii").splitlines():
            match = _CHECKSUM_LINE.fullmatch(line)
            if (
                match is None
                or not _manifest_name(match[1])
                or not self._matches_version(match[1])
                or match[1] in files
            ):
                raise ValueError("invalid checksum entry for the exact Node.js release")
            files.add(match[1])
        if f"node-{self.version}.tar.gz" not in files:
            raise ValueError("checksum manifest lacks the exact release source archive")
        return self._fact(io._digest(raw), "yes" if self.filename in files else "no")
