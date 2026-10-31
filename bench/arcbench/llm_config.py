"""LLM provider configuration: .env loading, CLI overrides, model recommendations."""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import console

if TYPE_CHECKING:
    from app.llm.config import LLMSettings

# Models known to handle the DSL's nested schema reliably.
# Both 8B general-purpose models (llama3.1, mistral) and all coder variants
# fail on the TranslationEnvelope because they:
#   - produce camelCase field names (proposalId) instead of snake_case (proposal_id)
#   - invent operators like 'len', 'list', 'iff-then' not in ExprOp
#   - emit raw bool/int literals where typed Expr objects are required
RECOMMENDED_MODELS = ["qwen2.5:14b", "qwen2.5:32b"]
WEAK_MODEL_PATTERNS = ["coder"]
WEAK_SIZE_THRESHOLD_B = 10  # models smaller than ~10B are unreliable on this schema


# ── .env loader ───────────────────────────────────────────────────────────────

def _load_env_file(path: Path) -> None:
    """Parse a .env file and populate os.environ.

    Rules:
    - Blank lines and lines starting with # are skipped.
    - Existing environment variables are NEVER overwritten (actual env wins).
    - Values may be optionally quoted with ' or "; quotes are stripped.
    - Leading 'export ' is stripped.
    - Inline comments (# after value) are not stripped — keep values clean.
    """
    if not path.exists():
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip('\n')
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, val = stripped.partition("=")
            key = key.strip().removeprefix("export ").strip()
            val = val.strip()
            if not key:
                continue
            if len(val) >= 2 and val[0] in ('"', "'") and val[-1] == val[0]:
                val = val[1:-1]
            if key not in os.environ:
                os.environ[key] = val


# ── CLI overrides ─────────────────────────────────────────────────────────────

def apply_cli_overrides(args: argparse.Namespace) -> None:
    if args.model is not None:
        # Write to whichever model env the active provider reads.
        provider = os.environ.get("POLICYPROOF_LLM_PROVIDER", "disabled").strip().casefold()
        if provider == "gemini":
            os.environ["GEMINI_MODEL"] = args.model
        elif provider == "openai":
            os.environ["OPENAI_MODEL"] = args.model
        elif provider == "ollama":
            os.environ["OLLAMA_MODEL"] = args.model
        else:
            # Provider not resolved yet; set all model env keys so from_env
            # picks the right one after .env / _check_env.
            os.environ["GEMINI_MODEL"] = args.model
            os.environ["OPENAI_MODEL"] = args.model
            os.environ["OLLAMA_MODEL"] = args.model
    if args.llm_timeout is not None:
        os.environ["OPENAI_TIMEOUT_SECONDS"] = str(args.llm_timeout)


# ── provider helpers ──────────────────────────────────────────────────────────

def _provider_display_name(settings: LLMSettings) -> str:
    if settings.provider == "gemini":
        return "Gemini"
    if settings.provider == "ollama":
        return "Ollama (openai-compat)"
    if settings.base_url:
        return f"openai-compat ({settings.base_url})"
    return "openai"


def print_config(settings: LLMSettings) -> None:
    print()
    console.field("LLM provider", _provider_display_name(settings))
    console.field("Model", settings.model)
    if settings.provider != "gemini":
        console.field("API mode", settings.api_mode)
    console.field("LLM timeout", f"{settings.timeout_seconds:g} s")
    if settings.base_url:
        console.field("Base URL", settings.base_url)


# ── model capability warning ──────────────────────────────────────────────────

def _warn_if_weak_model(model: str) -> None:
    name = model.lower()
    is_coder = any(p in name for p in WEAK_MODEL_PATTERNS)
    size_b: float | None = None
    m = re.search(r"(\d+(?:\.\d+)?)b", name)
    if m:
        size_b = float(m.group(1))
    is_small = size_b is not None and size_b < WEAK_SIZE_THRESHOLD_B

    if is_coder or is_small:
        reason = []
        if is_coder:
            reason.append("coder variant")
        if is_small:
            reason.append(f"{size_b:.0f}B parameters (< {WEAK_SIZE_THRESHOLD_B}B threshold)")
        console.warn(f"Model '{model}' may struggle with the DSL schema ({', '.join(reason)}).")
        console.warn("Recommended models: " + ", ".join(RECOMMENDED_MODELS))


# ── raw LLM calls (no output_schema injection) ────────────────────────────────
#
# The provider's _chat_generate() appends an 8,000-char Pydantic JSON schema
# dump to every user payload as "output_schema". For local models this
# contradicts our human-readable system prompt and produces hallucinated field
# names. Both Phase 1 and Phase 2 bypass the service layer and call the OpenAI
# SDK client directly so only our prompts reach the model.

def _extract_raw_client(provider: Any) -> Any:
    """Unwrap a caching layer if present and return the underlying OpenAI client."""
    from app.llm.cache import CachingStructuredOutputProvider  # noqa: PLC0415
    target: Any = provider.provider if isinstance(provider, CachingStructuredOutputProvider) else provider
    return target.client
