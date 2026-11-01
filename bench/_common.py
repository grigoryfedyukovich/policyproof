"""Small benchmark primitives independent of any numbered experiment.

The historical Step 3G/3J modules retain their public functions and exception
class. Their wrappers supply live dependencies explicitly, preserving callers
that patch those original module attributes. New utilities can use this module
without importing the full CAR runner or experiment orchestration.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any


def canonical_sha(
    value: Any,
    *,
    json_module: ModuleType = json,
    hashlib_module: ModuleType = hashlib,
) -> str:
    """Hash the unchanged compact, sorted, UTF-8 JSON representation."""
    return hashlib_module.sha256(json_module.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")).hexdigest()


def _safe_dest(root: Path, target: Path) -> Path:
    """Keep the historical destination check, including its root semantics."""
    dest = target.resolve()
    if dest == root / "frozen" or (root / "frozen") in dest.parents or dest == root / "runs" or (root / "runs") in dest.parents:
        raise ValueError("output must not modify frozen files or run results")
    return dest


def require_hash(
    obj: dict[str, Any],
    label: str,
    *,
    error_type: type[ValueError],
    hash_value: Callable[[Any], str] = canonical_sha,
) -> None:
    """Validate a sealed record using its caller's hash and error contracts."""
    if not isinstance(obj, dict) or not isinstance(obj.get("evidence_sha256"), str):
        raise error_type(f"{label}: missing evidence digest")
    rest = {k: v for k, v in obj.items() if k != "evidence_sha256"}
    if hash_value(rest) != obj["evidence_sha256"]:
        raise error_type(f"{label}: altered or malformed evidence digest")
