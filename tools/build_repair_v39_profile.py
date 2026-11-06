#!/usr/bin/env python3
"""Build/check additive v3.9 code and exact stage2 CHANGELOG recovery artifacts."""

from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "bench/commitment_repair_v39_semantics.py",
    "bench/commitment_repair_v39.py",
    "bench/model_job_requests_v2.py",
    "bench/source_fidelity_review.py",
    "bench/source_fidelity_review_v2.py",
    "bench/source_fidelity_review_v3.py",
)
CODE_ARCHIVE = "profiles/additions/commitment-repair-v39.zip"
CODE_MANIFEST = "profiles/additions/commitment-repair-v39-manifest.json"
METADATA_ARCHIVE = "profiles/additions/stage2-changelog-recovery.zip"
REGISTRY = "profiles/registry-v2.json"
PARENT_REGISTRY = "profiles/registry.json"
PROFILE = "commitment-repair-034-v39"
PARENT_PROFILE = "commitment-repair-034-v38"
TIMESTAMP = (2026, 11, 6, 0, 0, 0)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def zipped(contents):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in contents.items():
            member = zipfile.ZipInfo(name, date_time=TIMESTAMP)
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            member.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(member, data)
    return output.getvalue()


def historical_changelog(parent, supplied):
    descriptor = parent["source_manifests"][parent["base_manifest"]]
    manifest_raw = (ROOT / descriptor["path"]).read_bytes()
    if sha(manifest_raw) != descriptor["sha256"]:
        raise ValueError("Historical base manifest hash changed")
    manifest = json.loads(manifest_raw)
    entries = [entry for entry in manifest["files"] if entry["source"] == "CHANGELOG.md"]
    if len(entries) != 1 or entries[0]["path"] != "CHANGELOG.md":
        raise ValueError("Historical CHANGELOG inventory is not unique")
    if supplied is not None:
        raw = Path(supplied).read_bytes()
    else:
        with zipfile.ZipFile(ROOT / METADATA_ARCHIVE) as archive:
            members = archive.infolist()
            if len(members) != 1 or members[0].filename != "CHANGELOG.md":
                raise ValueError("Recovery archive must contain only CHANGELOG.md")
            raw = archive.read(members[0])
    if len(raw) != entries[0]["size"] or sha(raw) != entries[0]["sha256"]:
        raise ValueError("Supplied CHANGELOG does not match the immutable historical inventory")
    return raw


def build(*, check=False, changelog=None):
    parent_raw = (ROOT / PARENT_REGISTRY).read_bytes()
    parent = json.loads(parent_raw)
    contents = {name: (ROOT / name).read_bytes() for name in SOURCES}
    code_archive = zipped(contents)
    code_manifest = encoded(
        dict(
            format="policyproof-source-inventory-v1",
            label="ledger-authored-commitment-repair-v3.9-full-sort-and-collection",
            archive_sha256=sha(code_archive),
            files=[
                dict(path=name, source=name, sha256=sha(raw), size=len(raw))
                for name, raw in contents.items()
            ],
        )
    )
    metadata_archive = zipped({"CHANGELOG.md": historical_changelog(parent, changelog)})
    definition = copy.deepcopy(parent["profiles"][PARENT_PROFILE])
    definition.update(
        commands={"repair": "bench/commitment_repair_v39.py"},
        description="Versioned referenced numeric full-sort and joint uncertainty validation, with the v39-bound operator collection API and fixed-v3 source-review dependencies.",
        overlays=[*definition["overlays"], "commitment-repair-v39"],
    )
    definition["parameters"].update(
        validation_policy="referenced-numeric-full-sort-robustness-v1",
        request_collection="native-v39-model-job-outcome-v1",
        qualification="Development-only numeric successor. Source identity is bound to the selected isolated runtime. New source-review judgments and prospective model performance are not implied by packaging or mathematical certificates.",
    )
    registry = encoded(
        dict(
            format="policyproof-profile-registry-v2",
            parent_registry=dict(path=PARENT_REGISTRY, sha256=sha(parent_raw)),
            base_metadata_recovery=dict(path=METADATA_ARCHIVE, sha256=sha(metadata_archive)),
            source_manifests={
                "commitment-repair-v39": dict(
                    path=CODE_MANIFEST, sha256=sha(code_manifest), archive_sha256=sha(code_archive)
                )
            },
            profiles={PROFILE: definition},
        )
    )
    outputs = {
        CODE_ARCHIVE: code_archive,
        CODE_MANIFEST: code_manifest,
        METADATA_ARCHIVE: metadata_archive,
        REGISTRY: registry,
    }
    # Validate all existing outputs before creating any missing artifact. Never
    # overwrite a prior artifact with different bytes or edit the parent registry.
    for name, expected in outputs.items():
        path = ROOT / name
        if path.exists() and path.read_bytes() != expected:
            raise ValueError("Existing additive artifact differs: " + name)
        if check and not path.exists():
            raise ValueError("Missing additive artifact: " + name)
    if not check:
        for name, raw in outputs.items():
            path = ROOT / name
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as stream:
                    stream.write(raw)
    return dict(
        profile=PROFILE, checked=check, outputs={name: sha(raw) for name, raw in outputs.items()}
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--historical-changelog",
        type=Path,
        help="Exact recovered bytes for first construction only; no Git dependency thereafter.",
    )
    arguments = parser.parse_args()
    try:
        print(json.dumps(build(check=arguments.check, changelog=arguments.historical_changelog)))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
