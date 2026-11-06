#!/usr/bin/env python3
"""Build/check the deterministic code-only v3.8 observation-grouping overlay."""

import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "bench/commitment_repair_v38_semantics.py",
    "bench/commitment_repair_v38.py",
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def build(check=False):
    contents = {name: (ROOT / name).read_bytes() for name in SOURCES}
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in contents.items():
            member = zipfile.ZipInfo(name, date_time=(2026, 11, 5, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            member.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(member, data)
    zipped = stream.getvalue()
    manifest = dict(
        format="policyproof-source-inventory-v1",
        label="ledger-authored-commitment-repair-v3.8-observation-grouping",
        archive_sha256=sha(zipped),
        files=[
            dict(path=name, source=name, sha256=sha(data), size=len(data))
            for name, data in contents.items()
        ],
    )
    raw = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    outputs = {
        "profiles/additions/commitment-repair-v38.zip": zipped,
        "profiles/additions/commitment-repair-v38-manifest.json": raw,
    }
    for relative, data in outputs.items():
        path = ROOT / relative
        if check:
            if path.read_bytes() != data:
                raise ValueError("registered overlay differs: " + relative)
        else:
            path.write_bytes(data)
    return dict(
        path="profiles/additions/commitment-repair-v38-manifest.json",
        sha256=sha(raw),
        archive_sha256=sha(zipped),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    print(json.dumps(build(parser.parse_args().check), sort_keys=True))
