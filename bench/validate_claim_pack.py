#!/usr/bin/env python3
"""Read-only public validation; preserve original first replies and never retry."""

import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]

import direct_measurement as journal  # noqa: E402
from app.translation.claim_policy import validate_response  # noqa: E402


def validate_pack(path):
    rows = []
    with zipfile.ZipFile(path) as z:
        if (
            len(z.namelist()) != len(set(z.namelist()))
            or sum(i.file_size for i in z.infolist()) > 200_000_000
        ):
            raise ValueError("duplicate ZIP members or oversized pack")
        manifest = journal.parse_json(z.read("manifest.json"))
        for tid, task in manifest["tasks"].items():
            envelope = journal.parse_json(z.read(f"tasks/{tid}/response.json"))
            if envelope.get("response") is None:
                rows.append({"task": tid, "status": "BLANK"})
                continue
            try:
                frame = journal.parse_json(z.read(f"tasks/{tid}/request.json"))
                if (
                    envelope["request_sha256"] != task["request_sha256"]
                    or task["request_sha256"] != frame["request_sha256"]
                ):
                    raise ValueError("response/request binding changed")
                if not isinstance(envelope["response"], dict) or any(
                    not isinstance(envelope.get(k), str) or not envelope[k].strip()
                    for k in ("provider", "model", "settings")
                ):
                    raise ValueError("response and actual filling metadata required")
                _, changes = validate_response(frame, envelope["response"])
                rows.append({"task": tid, "status": "VALID", "citation_alignments": changes})
            except ValueError as error:
                rows.append({"task": tid, "status": "INVALID", "error": str(error)})
    return {
        "tasks": len(rows),
        "valid": sum(r["status"] == "VALID" for r in rows),
        "invalid": sum(r["status"] == "INVALID" for r in rows),
        "blank": sum(r["status"] == "BLANK" for r in rows),
        "rows": rows,
        "qualification": "Structural validation only. Keep the first reply even if invalid; operator verifies original nonresponse bytes and owns corrections.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    result = validate_pack(args.archive)
    journal.write(args.report, result)
    if result["invalid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
