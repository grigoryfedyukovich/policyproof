#!/usr/bin/env python3
"""Validate a public filling ZIP without operator files, labels or network access."""

# ruff: noqa: E402
import argparse
import json
import sys
import zipfile
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "backend")]
from app.translation.clause_pack_validation import validate_pack


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.report and args.report.resolve() == args.archive.resolve():
        parser.error("report must not replace the input archive")
    try:
        result = validate_pack(args.archive)
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as error:
        parser.exit(2, "invalid public pack: " + str(error) + "\n")
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        args.report.write_text(text)
    print(text, end="")
    return int(not result["ready_for_intake"])


if __name__ == "__main__":
    raise SystemExit(main())
