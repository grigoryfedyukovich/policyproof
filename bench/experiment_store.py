"""Lightweight local experiment persistence (no database drivers).

Stores content-addressed policy modules and append-only run manifests under
``experiments/`` at the repo root (or a caller-supplied root).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class LocalExperimentStore:
    """Filesystem store for policy dumps and run logs."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else Path("experiments")
        self.policies_dir = self.root / "policies"
        self.runs_path = self.root / "runs.jsonl"
        self.policies_dir.mkdir(parents=True, exist_ok=True)
        self.root.mkdir(parents=True, exist_ok=True)

    def save_policy(self, policy_module: Any, semantic_hash: str | None = None) -> str:
        """Serialize a PolicyModule to ``policies/policy_<hash>.json``.

        Returns the content hash used in the filename.
        """
        if semantic_hash is None:
            from app.dsl.hashes import module_semantic_hash

            semantic_hash = module_semantic_hash(policy_module)
        path = self.policies_dir / f"policy_{semantic_hash}.json"
        payload = policy_module.model_dump(mode="json")
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return semantic_hash

    def log_run(self, run_manifest: dict[str, Any]) -> None:
        """Append one JSON object to ``runs.jsonl``."""
        record = {
            "logged_at": datetime.now(UTC).isoformat(),
            **run_manifest,
        }
        with self.runs_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, default=str) + "\n")
