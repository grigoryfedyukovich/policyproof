#!/usr/bin/env python3
"""Create an immutable, label-independent held-out split manifest.

Membership uses only each exact item ID and the supplied salt. It is stable
under row reordering, label changes, and addition or removal of other IDs.
Excluded IDs stay in development; exclusions absent from the input are ignored.
The fraction is a per-ID hash threshold, not a promise of an exact cohort size.

This is a compatible restoration from the repository's tests and runbooks, not
the unavailable historical implementation. The named algorithm makes that
distinction explicit: SHA-256 of UTF-8 compact JSON [salt, ID], interpreted using
its most significant 53 bits as a number in [0, 1). Preserve existing manifests
instead of recreating historical partitions with this implementation.

Choosing a new salt does not make previously inspected data unseen. Register
the salt, exclusions, and configuration before inspecting held-out outcomes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

ALGORITHM = "sha256-json-salt-id-top53-v1"
FORMAT = "policyproof-heldout-split-v1"


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _bucket(item_id: str, salt: str) -> float:
    """Return a stable hash bucket in [0, 1); labels never enter the hash."""
    item_id, salt = _text(item_id, "item ID"), _text(salt, "salt")
    digest = hashlib.sha256(_json_bytes([salt, item_id])).digest()
    # Exactly representable in binary64, including at the upper boundary.
    return (int.from_bytes(digest[:8], "big") >> 11) / (1 << 53)


def build_manifest(
    rows: Iterable[Mapping[str, Any]],
    heldout_fraction: float,
    salt: str,
    exclude_from_heldout: Iterable[str] = (),
) -> dict[str, Any]:
    """Partition IDs without consulting labels or depending on input row order.

    Duplicate or missing IDs are errors rather than silently collapsed rows.
    Fractions 0 and 1 are allowed. Only exclusions present in the input cohort
    are recorded. Neither timestamps nor label-dependent corpus digests enter
    the manifest, so equivalent ID/configuration inputs produce identical JSON.
    """
    if (
        isinstance(heldout_fraction, bool)
        or not isinstance(heldout_fraction, (int, float))
        or not math.isfinite(heldout_fraction)
        or not 0 <= heldout_fraction <= 1
    ):
        raise ValueError("heldout_fraction must be a finite number between 0 and 1")
    salt = _text(salt, "salt")
    if isinstance(rows, (str, bytes, Mapping)):
        raise ValueError("rows must be an iterable of objects with item IDs")
    ids: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"row {index} must be an object with an item ID")
        item_id = _text(row.get("id"), f"row {index} item ID")
        if item_id in ids:
            raise ValueError(f"duplicate item ID: {item_id}")
        ids.add(item_id)
    if isinstance(exclude_from_heldout, (str, bytes)):
        raise ValueError("exclude_from_heldout must be an iterable of item IDs")
    exclusions = {_text(item, "excluded item ID") for item in exclude_from_heldout} & ids
    ordered_ids = sorted(ids)
    heldout = [
        item
        for item in ordered_ids
        if item not in exclusions and _bucket(item, salt) < heldout_fraction
    ]
    heldout_set = set(heldout)
    return {
        "format": FORMAT,
        "algorithm": ALGORITHM,
        "heldout_fraction": float(heldout_fraction),
        "salt_sha256": hashlib.sha256(salt.encode("utf-8")).hexdigest(),
        "ids_sha256": hashlib.sha256(_json_bytes(ordered_ids)).hexdigest(),
        "development": [item for item in ordered_ids if item not in heldout_set],
        "heldout": heldout,
        "excluded_from_heldout": sorted(exclusions),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True, help="directory containing split JSON")
    parser.add_argument("--split", default="dev", help="split filename stem (default: dev)")
    parser.add_argument("--heldout-fraction", type=float, default=0.3)
    parser.add_argument("--salt", required=True, help="preregistered partition salt")
    parser.add_argument("--exclude-from-heldout", nargs="*", default=[], metavar="ID")
    parser.add_argument(
        "--output", type=Path, required=True, help="new manifest; never overwritten"
    )
    args = parser.parse_args(argv)
    if not args.split or args.split in {".", ".."} or "/" in args.split or "\\" in args.split:
        parser.error("--split must be a filename stem, without path separators")
    try:
        source = args.base / f"{args.split}.json"
        rows = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise ValueError("corpus split must be a JSON array of objects with item IDs")
        manifest = build_manifest(rows, args.heldout_fraction, args.salt, args.exclude_from_heldout)
        manifest["split"] = args.split
        content = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation also rejects existing and dangling symlink targets.
        with args.output.open("x", encoding="utf-8", newline="\n") as output:
            output.write(content)
    except FileExistsError:
        parser.error(f"output already exists; choose a new path: {args.output}")
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))
    print(
        f"{len(manifest['development'])} development, {len(manifest['heldout'])} held out; "
        f"manifest: {args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
