from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class EvaluationPathError(ValueError):
    """Raised when an evaluation path escapes the configured storage root."""


@dataclass(frozen=True)
class EvaluationPathSandbox:
    """Resolve API-supplied evaluation paths below one administrator-owned root.

    Relative paths are interpreted below ``root``. Absolute paths are accepted only
    when they already resolve below ``root``. Resolution follows existing symlinks,
    which prevents ``..`` and symlink traversal from escaping the sandbox.
    """

    root: Path

    def __post_init__(self) -> None:
        resolved = self.root.expanduser().resolve()
        resolved.mkdir(parents=True, exist_ok=True)
        object.__setattr__(self, "root", resolved)

    @classmethod
    def from_env(cls) -> EvaluationPathSandbox:
        configured = os.getenv("POLICYPROOF_EVAL_ROOT")
        root = Path(configured) if configured else Path.cwd() / "evals"
        return cls(root=root)

    def _resolve(self, raw: str | Path) -> Path:
        value = Path(raw).expanduser()
        candidate = value if value.is_absolute() else self.root / value
        resolved = candidate.resolve(strict=False)
        if not resolved.is_relative_to(self.root):
            raise EvaluationPathError("path is outside the configured evaluation root")
        return resolved

    def input_directory(self, raw: str | Path) -> Path:
        resolved = self._resolve(raw)
        if not resolved.is_dir():
            raise EvaluationPathError("evaluation input directory does not exist")
        return resolved

    def input_file(self, raw: str | Path) -> Path:
        resolved = self._resolve(raw)
        if not resolved.is_file():
            raise EvaluationPathError("evaluation input file does not exist")
        return resolved

    def output_directory(self, raw: str | Path) -> Path:
        resolved = self._resolve(raw)
        if resolved == self.root:
            raise EvaluationPathError("the evaluation root itself cannot be an output package")
        parent = resolved.parent.resolve(strict=False)
        if not parent.is_relative_to(self.root):
            raise EvaluationPathError("output parent is outside the evaluation root")
        return resolved
