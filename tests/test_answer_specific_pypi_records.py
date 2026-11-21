import hashlib
import json

import pytest

from bench.answer_specific_pypi_records import wheel_minimum_fact

PACKAGE = "example-project"
VERSION = "1.2.0"
FILENAME = f"example_project-{VERSION}-py3-none-any.whl"
FILE_URL = f"https://files.pythonhosted.org/packages/aa/bb/wheel/{FILENAME}"
METADATA_URL = FILE_URL + ".metadata"
SCOPE = "exact published distribution file"


def _json(*, requirement=">=3.9", name=PACKAGE, version=VERSION, **file_fields):
    return {
        "info": {"name": name, "version": version, "requires_python": ">=3.12"},
        "urls": [
            {"filename": f"example_project-{VERSION}.tar.gz", "requires_python": ">=3.12"},
            {
                "filename": FILENAME,
                "packagetype": "bdist_wheel",
                "url": FILE_URL,
                "requires_python": requirement,
                **file_fields,
            },
        ],
    }


def _metadata(*, requirement=">=3.9", name="Example_Project", version=VERSION):
    headers = ["Metadata-Version: 2.4"]
    for key, value in (("Name", name), ("Version", version), ("Requires-Python", requirement)):
        if value is not None:
            headers.append(f"{key}: {value}")
    return ("\r\n".join(headers) + "\r\n\r\nDescription body\r\n").encode()


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _read(release, metadata, **settings):
    release_json = json.dumps(release).encode()
    return wheel_minimum_fact(
        release_json,
        metadata,
        **{
            "release_sha256": _digest(release_json),
            "metadata_sha256": None if metadata is None else _digest(metadata),
            "metadata_url": None if metadata is None else METADATA_URL,
            "package": PACKAGE,
            "version": VERSION,
            "filename": FILENAME,
            "runtime": (3, 9, 21),
            "scope": SCOPE,
            **settings,
        },
    )


@pytest.mark.parametrize(
    ("runtime", "expected"),
    [((3, 8, 99), "no"), ((3, 9, 0), "yes"), ((3, 9, 21), "yes"), ((4, 0, 0), "yes")],
)
def test_single_inclusive_minimum_comes_from_exact_file(runtime, expected):
    fact = _read(_json(), _metadata(requirement=">= 3.9"), runtime=runtime)
    assert fact.reply == expected
    assert fact.identity() == {
        "kind": "PyPI wheel metadata",
        "subject": FILENAME,
        "field": "single minimum Python version",
        "scope": SCOPE,
    }
    assert fact.question == (
        f"Is the minimum Python version declared for {FILENAME} at most {runtime[0]}.{runtime[1]}?"
    )


def test_fact_pin_binds_both_captures():
    release = _json()
    metadata = _metadata()
    original = _read(release, metadata)
    changed_listing = _read({**release, "upload_check": "same field content"}, metadata)
    changed_metadata = _read(release, metadata + b"Extra body text")
    assert {original.reply, changed_listing.reply, changed_metadata.reply} == {"yes"}
    assert (
        len(
            {
                original.snapshot_sha256,
                changed_listing.snapshot_sha256,
                changed_metadata.snapshot_sha256,
            }
        )
        == 3
    )


@pytest.mark.parametrize("requirement", [">=3.7,<4.0", ">3.9", ">=3.9.1", "~=3.9", "==3.9.*"])
def test_out_of_scope_requirement_stays_unknown(requirement):
    assert (
        _read(_json(requirement=requirement), _metadata(requirement=requirement)).reply == "unknown"
    )


@pytest.mark.parametrize(
    ("release", "metadata"),
    [
        (_json(), None),
        (_json(requirement=None), _metadata()),
        (_json(), _metadata(requirement=None)),
        (_json(), _metadata(name=None)),
        (_json(), _metadata(version=None)),
        (_json(url=None), _metadata()),
        (_json(packagetype=None), _metadata()),
        (_json(name=None), _metadata()),
        (_json(filename=FILENAME.replace("any.whl", "win_arm64.whl")), _metadata()),
    ],
)
def test_missing_evidence_is_unknown_without_reusing_sibling_data(release, metadata):
    assert _read(release, metadata).reply == "unknown"


@pytest.mark.parametrize(
    ("release", "metadata", "error"),
    [
        (_json(name="other"), _metadata(), "project name"),
        (_json(version="1.2.1"), _metadata(), "release version"),
        (_json(), _metadata(name="other"), "project name"),
        (_json(), _metadata(version="1.2.1"), "release version"),
        (_json(), _metadata(requirement=">=3.10"), "Requires-Python differs"),
        (_json(requirement=True), _metadata(), "must be text"),
        (_json(packagetype="sdist"), _metadata(), "not a wheel"),
        (_json(url=FILE_URL.replace(FILENAME, "similar.whl")), _metadata(), "exact official"),
        (
            _json(url=FILE_URL.replace("files.pythonhosted.org", "mirror.internal")),
            _metadata(),
            "exact official",
        ),
        (
            _json(),
            _metadata().replace(b"Version: 1.2.0\r\n", b"Version: 1.2.0\r\nVersion: 1.2.0\r\n"),
            "duplicate Version",
        ),
    ],
)
def test_conflicting_selected_record_or_metadata_is_rejected(release, metadata, error):
    with pytest.raises(ValueError, match=error):
        _read(release, metadata)


def test_duplicate_exact_filename_is_rejected():
    release = _json()
    release["urls"].append(release["urls"][-1].copy())
    with pytest.raises(ValueError, match="duplicate entry"):
        _read(release, _metadata())


@pytest.mark.parametrize(
    ("settings", "error"),
    [
        ({"metadata_url": FILE_URL.replace("/aa/", "/ab/") + ".metadata"}, "does not match"),
        (
            {"metadata_url": METADATA_URL.replace("files.pythonhosted.org", "private.example")},
            "exact official",
        ),
        ({"metadata_url": None}, "needs its own SHA-256 pin and exact URL"),
        ({"metadata_sha256": None}, "needs its own SHA-256 pin and exact URL"),
        ({"metadata_sha256": "0" * 64}, "does not match its SHA-256 pin"),
        ({"release_sha256": "0" * 64}, "does not match its SHA-256 pin"),
        (
            {"filename": FILENAME.replace("example_project", "other_project")},
            "exact project and version",
        ),
        ({"filename": FILENAME.replace(VERSION, "1.2.1")}, "exact project and version"),
        ({"runtime": (3, 9)}, "exact major/minor/micro"),
        ({"runtime": (3, False, 21)}, "exact major/minor/micro"),
    ],
)
def test_requires_exact_qualified_wheel_identity_and_runtime(settings, error):
    with pytest.raises(ValueError, match=error):
        _read(_json(), _metadata(), **settings)
