"""Mutable per-run state shared across the arcbench modules.

Always read as ``state.NAME`` and write as ``state.NAME = ...``.  A
``from .state import NAME`` would capture a stale copy as soon as ``main()``
reassigns it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

_ACTIVE_REFINEMENT_RUNTIME: Any = None


# Per-run isolation context. Set at the start of main() so _raw_call can
# refuse a leaked payload without threading the item dict through every
# formalize/encode helper.
_HELD_OUT_LEAK_STRINGS: list[str] = []
_RUN_LEAK_META: dict[str, Any] = {}

# Which LLM provider this process is talking to (settings.provider from
# main()'s LLMSettings.from_env(), or "openai" in replay mode, where
# _raw_call never reaches the network branch that reads this). Same
# rationale as _HELD_OUT_LEAK_STRINGS above: _raw_call is the one choke
# point every formalize/scenario/question/repair call funnels through, so
# rather than thread a new "is this Ollama" parameter through every one of
# those wrapper functions, it reads this instead.
_LLM_PROVIDER_NAME = "openai"

# Per-call wall-clock timings (seconds) for every _raw_call() this process
# makes. Reset at the start of each item's run (see main()) — batch_run.py
# gives each item its own subprocess, so there is never cross-item
# contamination, but a single arc_bench.py invocation can still make many
# calls (atom extraction ×N, premise, question, repairs) and this is the
# one place all of them funnel through. Exists to answer "why did this item
# take so long" directly from the trace instead of by diffing trace_dir
# timestamps across a whole batch after the fact — a slow LOCAL model call
# with no retries, no errors, and small input is otherwise invisible: the
# trace shows a normal-looking request and a normal-looking response with
# nothing to indicate the ten extra minutes that happened between them.
_LLM_CALL_TIMINGS: list[float] = []

# Per-call token usage (prompt / completion / total). Populated alongside
# timings for every _raw_call(). Values may be provider-reported or, when
# the API omits usage (or the call is replayed), a lightweight estimate
# from character length (~4 chars/token). Aggregate printed at end of run.
_LLM_TOKEN_STATS: list[dict[str, int | bool]] = []

# Per-item structured-CAR extraction quality metrics. Populated by
# _report_unsupported_atom_rate for car_monolithic/frontier paths and persisted
# in experiments/runs.jsonl so prompt variants can be compared without scraping
# terminal output.
_CAR_EXTRACTION_STATS: dict[str, int | float] = {}


_WORK_DIR: Path | None = None
# Set for --consume-bundle: no live LLM, no repair hops, LLM audits skipped
# (deterministic semantic audit still runs). Not a "supported=true" stub.
_CONSUME_BUNDLE_MODE: bool = False
# Set for --refine-bundle. The runner always executes the normal consume path
# as far as a typed claim permits, even when translation audits already imply
# the final answer must abstain. Solver evidence is then used to localize
# refinement: SAT countermodels -> suspect policy rules; UNSAT -> core policy
# rules. Only when the verifier yields no policy target do phase-2 translation
# diagnostics directly emit refine_scenario/refine_question packs.
_REFINE_BUNDLE_MODE: bool = False


_VOCAB_CACHE: dict | None = None
