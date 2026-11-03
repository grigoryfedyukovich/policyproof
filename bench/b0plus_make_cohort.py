#!/usr/bin/env python3
"""Create a fresh, small evaluation corpus without modifying the original.

No model calls or gold-derived selection. --items must be predeclared by the
operator. The replay's --base points at the generated cohort directory.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def make_cohort(*, base: Path, output: Path, split: str, items: list[str]) -> None:
    if not items or len(items) != len(set(items)):
        raise ValueError("provide a nonempty, duplicate-free list of item IDs")
    if output.exists():
        raise FileExistsError(f"refusing to overwrite existing cohort: {output}")
    split_file = base / f"{split}.json"
    documents_file = base / "documents.json"
    if not split_file.is_file() or not documents_file.is_file():
        raise FileNotFoundError("--base must contain split JSON and documents.json")
    rows = json.loads(split_file.read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in rows}
    missing = set(items) - set(by_id)
    if missing:
        raise ValueError(f"IDs absent from {split_file}: {sorted(missing)}")
    output.mkdir(parents=True)
    # Keep order from the explicit operator cohort manifest, not gold labels.
    (output / f"{split}.json").write_text(
        json.dumps([by_id[i] for i in items], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    shutil.copy2(documents_file, output / "documents.json")
    (output / "cohort_ids.txt").write_text("\n".join(items) + "\n", encoding="utf-8")
    print(f"Created {output} with {len(items)} {split} items; original unchanged")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--split", default="dev")
    p.add_argument("--items", nargs="+", required=True,
                   help="Operator-chosen, preregistered item IDs; never derive from gold")
    args = p.parse_args()
    make_cohort(base=args.base, output=args.output, split=args.split, items=args.items)


if __name__ == "__main__":
    main()
