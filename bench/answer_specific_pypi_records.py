"""Exact PyPI file listings and corroborated wheel metadata."""

from __future__ import annotations

import re
from datetime import date, datetime
from email.parser import BytesParser
from typing import Any
from urllib.parse import unquote, urlsplit

from bench import answer_specific_experiment_io as io
from bench.answer_specific_catalogue_records import CatalogueFact, load_json, verify_snapshot
from bench.answer_specific_policy_qa_v1 import FactReply
from bench.answer_specific_record_answer import DatedSourceText

_PACKAGE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?")
_WHEEL = re.compile(
    r"([A-Za-z0-9_.]+)-([0-9][A-Za-z0-9_.+!]*)"
    r"(?:-[0-9][A-Za-z0-9_.]*)?-(?:[A-Za-z0-9_.]+-){2}[A-Za-z0-9_.]+\.whl"
)
_MINIMUM = re.compile(r">=[ \t]*(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
_EXCLUDED_MINOR = re.compile(r"!=[ \t]*(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.\*")
_UTC_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z"
)


def _name(value: str) -> str:
    if not isinstance(value, str) or _PACKAGE.fullmatch(value) is None:
        raise ValueError("invalid PyPI project name")
    return re.sub(r"[-_.]+", "-", value).lower()


def _text(value: object, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    return value.strip() or None


def _matches_release(
    name: str | None, version: str | None, expected_name: str, expected_version: str
) -> bool:
    if name is not None and _name(name) != expected_name:
        raise ValueError("project name does not match the selected PyPI wheel")
    if version is not None and version != expected_version:
        raise ValueError("release version does not match the selected PyPI wheel")
    return name is not None and version is not None


def _validate_url(url: str, filename: str) -> None:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "files.pythonhosted.org"
        or parsed.geturl() != url
        or parsed.query
        or parsed.fragment
        or not parsed.path.startswith("/packages/")
        or unquote(parsed.path.rsplit("/", 1)[-1]) != filename
    ):
        raise ValueError("expected the exact official PyPI file URL")


def _release_file(rows: object, filename: str) -> dict[str, Any]:
    if rows is None:
        return {}
    if not isinstance(rows, list):
        raise ValueError("PyPI release urls must be an array")
    selected: dict[str, Any] = {}
    for row in rows:
        if not isinstance(row, dict) or _text(row.get("filename"), "PyPI filename") is None:
            raise ValueError("each PyPI file entry must have a filename")
        if row["filename"] != filename:
            continue
        if selected:
            raise ValueError("duplicate entry for the exact PyPI wheel filename")
        selected = row
    return selected


def _metadata_fields(raw: bytes) -> tuple[str | None, str | None, str | None]:
    metadata = BytesParser().parsebytes(raw, headersonly=True)
    if metadata.defects:
        raise ValueError("invalid PyPI wheel core metadata headers")
    fields = []
    for field in ("Name", "Version", "Requires-Python"):
        values = metadata.get_all(field, [])
        if len(values) > 1:
            raise ValueError(f"duplicate {field} in PyPI wheel metadata")
        fields.append(_text(values[0], field) if values else None)
    return fields[0], fields[1], fields[2]


def _wheel_name(package: str, version: str, filename: str) -> str:
    project = _name(package)
    wheel = _WHEEL.fullmatch(filename) if isinstance(filename, str) else None
    if wheel is None or _name(wheel[1]) != project or wheel[2] != version:
        raise ValueError("wheel filename must encode the exact project and version")
    return project


def _wheel_project(
    package: str,
    version: str,
    filename: str,
    runtime: tuple[int, int, int],
    scope: str,
) -> str:
    project = _wheel_name(package, version, filename)
    if (
        not isinstance(runtime, tuple)
        or len(runtime) != 3
        or any(type(part) is not int or part < 0 for part in runtime)
        or runtime[0] == 0
    ):
        raise ValueError("runtime must be an exact major/minor/micro release")
    if not isinstance(scope, str) or not scope.strip() or scope != scope.strip():
        raise ValueError("an exact official PyPI wheel scope is required")
    return project


def _wheel_listing(
    release_json: bytes, release_sha256: str, project: str, version: str, filename: str
) -> tuple[bool, dict[str, Any], str | None]:
    release = load_json(release_json, release_sha256)
    if not isinstance(release, dict):
        raise ValueError("PyPI release JSON must be an object")
    info = release.get("info", {})
    if not isinstance(info, dict):
        raise ValueError("PyPI release info must be an object")
    release_matches = _matches_release(
        _text(info.get("name"), "PyPI project name"),
        _text(info.get("version"), "PyPI release version"),
        project,
        version,
    )
    row = _release_file(release.get("urls"), filename)
    file_url = _text(row.get("url"), "PyPI file URL")
    if file_url is not None:
        _validate_url(file_url, filename)
    packagetype = _text(row.get("packagetype"), "PyPI file type")
    if packagetype not in {None, "bdist_wheel"}:
        raise ValueError("selected PyPI file entry is not a wheel")
    return release_matches and file_url is not None and packagetype is not None, row, file_url


def wheel_upload_source(
    release_json: bytes,
    *,
    release_sha256: str,
    release_url: str,
    package: str,
    version: str,
    filename: str,
    as_of: date,
) -> DatedSourceText:
    """Extract an exact wheel upload event supported by a pinned PyPI release.

    The upload timestamp establishes the event at the requested date. Mutable
    listing fields such as the current yanking status have no historical date.
    Missing entries provide no evidence of historical absence.
    """
    project = _wheel_name(package, version, filename)
    if release_url != f"https://pypi.org/pypi/{project}/{version}/json":
        raise ValueError("expected the official version-specific PyPI release URL")
    if type(as_of) is not date:
        raise ValueError("an exact target date is required")

    verified, row, url = _wheel_listing(release_json, release_sha256, project, version, filename)
    if not verified:
        raise ValueError("the exact upload is unavailable in the pinned release listing")
    stamp = row.get("upload_time_iso_8601")
    if not isinstance(stamp, str) or _UTC_TIMESTAMP.fullmatch(stamp) is None:
        raise ValueError("the upload must have an explicit UTC timestamp")
    uploaded = datetime.fromisoformat(stamp)
    if uploaded.date() > as_of:
        raise ValueError("the upload occurs after the target date")

    text = (
        f"PyPI project: {project}\n"
        f"Release: {version}\n"
        f"File: {filename}\n"
        f"Type: {row['packagetype']}\n"
        f"Uploaded at: {stamp}\n"
        f"File URL: {url}"
    )
    raw = text.encode("utf-8")
    return DatedSourceText(release_url, uploaded.date(), raw, io._digest(raw), ((0, len(text)),))


def _floor_reply(floor: re.Match[str] | None, runtime: tuple[int, int, int]) -> FactReply:
    if floor is None:
        return "unknown"
    return "yes" if runtime >= (int(floor[1]), int(floor[2]), 0) else "no"


def _listing_requirement_reply(requirement: str | None, runtime: tuple[int, int, int]) -> FactReply:
    floor: re.Match[str] | None = None
    excluded_minors: set[tuple[int, int]] = set()
    for term in (requirement or "").split(","):
        term = term.strip(" \t")
        if minimum := _MINIMUM.fullmatch(term):
            if floor is not None:
                return "unknown"
            floor = minimum
        elif excluded := _EXCLUDED_MINOR.fullmatch(term):
            excluded_minors.add((int(excluded[1]), int(excluded[2])))
        else:
            return "unknown"
    if floor is None:
        return "unknown"
    if runtime[:2] in excluded_minors:
        return "no"
    return _floor_reply(floor, runtime)


def wheel_listing_facts(
    release_json: bytes,
    *,
    release_sha256: str,
    package: str,
    version: str,
    filename: str,
    runtime: tuple[int, int, int],
    scope: str,
    full_requirement: bool = False,
) -> tuple[CatalogueFact, CatalogueFact]:
    """Read the selected wheel's listed interpreter requirement and yanking flag.

    The caller qualifies the release JSON. Both observations bind its exact
    bytes and matching file entry. Each missing value can remain unknown
    while the other is available. With full_requirement, one inclusive floor
    and explicit major.minor exclusions can be assessed for a stable interpreter.
    """
    project = _wheel_project(package, version, filename, runtime, scope)
    matched, row, _ = _wheel_listing(release_json, release_sha256, project, version, filename)
    floor_reply: FactReply = "unknown"
    non_yanked: FactReply = "unknown"
    if matched:
        requirement = _text(row.get("requires_python"), "PyPI Requires-Python")
        floor_reply = (
            _listing_requirement_reply(requirement, runtime)
            if full_requirement
            else _floor_reply(_MINIMUM.fullmatch(requirement or ""), runtime)
        )
        yanked = row.get("yanked")
        if yanked is not None:
            if not isinstance(yanked, bool):
                raise ValueError("PyPI yanked status must be Boolean")
            non_yanked = "no" if yanked else "yes"

    label = ".".join(str(value) for value in runtime)
    basis = (
        "its declared Requires-Python requirement"
        if full_requirement
        else "its minimum requirement"
    )
    return (
        CatalogueFact(
            kind="PyPI release file listing",
            subject=filename,
            field="listed Python requirement compatibility"
            if full_requirement
            else "listed Python floor compatibility",
            scope=scope,
            question=f"Does the PyPI listing for {filename} allow Python {label} under {basis}?",
            snapshot_sha256=release_sha256,
            reply=floor_reply,
        ),
        CatalogueFact(
            kind="PyPI release file listing",
            subject=filename,
            field="listed non-yanked status",
            scope=scope,
            question=f"Does PyPI list {filename} as not yanked?",
            snapshot_sha256=release_sha256,
            reply=non_yanked,
        ),
    )


def wheel_minimum_fact(
    release_json: bytes,
    wheel_metadata: bytes | None,
    *,
    release_sha256: str,
    metadata_sha256: str | None,
    metadata_url: str | None,
    package: str,
    version: str,
    filename: str,
    runtime: tuple[int, int, int],
    scope: str,
) -> CatalogueFact:
    """Check a stable interpreter version against that official wheel's declared floor.

    The caller qualifies the pinned release JSON and separately captured core
    metadata from its exact linked PyPI file. The resulting snapshot pin binds
    both captures. Private builds require their own record and source adapter.
    """
    project = _wheel_project(package, version, filename, runtime, scope)
    listing_matches, row, file_url = _wheel_listing(
        release_json, release_sha256, project, version, filename
    )

    if metadata_sha256 is not None and (
        not isinstance(metadata_sha256, str)
        or re.fullmatch(io._SHA_PATTERN, metadata_sha256) is None
    ):
        raise ValueError("invalid PyPI core metadata SHA-256 pin")
    if metadata_url is not None:
        if not isinstance(metadata_url, str):
            raise ValueError("PyPI wheel metadata URL must be text")
        _validate_url(metadata_url, filename + ".metadata")
        if file_url is not None and metadata_url != file_url + ".metadata":
            raise ValueError("PyPI core metadata URL does not match the selected wheel file")
    metadata_matches = False
    metadata_requirement = None
    if wheel_metadata is not None:
        if metadata_sha256 is None or metadata_url is None:
            raise ValueError("PyPI core metadata needs its own SHA-256 pin and exact URL")
        verify_snapshot(wheel_metadata, metadata_sha256)
        name, release_version, metadata_requirement = _metadata_fields(wheel_metadata)
        metadata_matches = _matches_release(name, release_version, project, version)
    listing_requirement = _text(row.get("requires_python"), "PyPI Requires-Python")
    floor = _MINIMUM.fullmatch(metadata_requirement) if metadata_requirement is not None else None
    if listing_requirement is not None and metadata_requirement is not None:
        listing_floor = _MINIMUM.fullmatch(listing_requirement)
        same_floor = (
            floor is not None
            and listing_floor is not None
            and floor.groups() == listing_floor.groups()
        )
        if listing_requirement != metadata_requirement and not same_floor:
            raise ValueError("Requires-Python differs between the selected file and its metadata")

    reply: FactReply = "unknown"
    if listing_matches and metadata_matches and listing_requirement:
        reply = _floor_reply(floor, runtime)
    return CatalogueFact(
        kind="PyPI wheel metadata",
        subject=filename,
        field="single minimum Python version",
        scope=scope,
        question=f"Is the minimum Python version declared for {filename} at most {runtime[0]}.{runtime[1]}?",
        snapshot_sha256=io._digest(io._canonical([release_sha256, metadata_sha256, metadata_url])),
        reply=reply,
    )
