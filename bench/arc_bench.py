"""
bench/arc_bench.py
==================
ConditionalQA × PolicyProof — single-item terminal experiment runner.

PAPER-CONFORMANCE REVISION
-------------------------
The default CAR path preserves explicit Boolean conditions and relation direction.
Queries may use any declared Boolean fact/action, including input facts and constants.
The solver finding describes the accepted formal theory. Incomplete policy, scenario,
or question translation blocks a committed natural-language answer, even after a
conclusive solver result. Live semantic-audit failure is incomplete translation;
explicit offline skipping is distinct and visible.
Necessity discharge and conjunction sensitivity are optional advisory diagnostics,
not extra logical premises or verdict gates. See docs/paper_conformance_audit.md.

Gold labels remain for post-run reporting only.  An abstention is reported as
an abstention for either gold label; it is never counted as a true negative.
Non-binary ConditionalQA answers remain unscored rather than being inferred
from a Boolean solver finding.

Pipeline (no server, no database):
  1. Load one QA item from ConditionalQA dev/train split.
  2. Build a NormalizedDocument from the complete source document. Annotator
     evidence spans are evaluation labels and are rejected as model input.
  3. FORMALIZE (Phase 1)  — policy text → PolicyModule (Rules).
       Modes (CLI --formalize-mode):
         monolithic      — one LLM call on the whole evidence block, freeform
                            PolicyDSL (legacy opt-in)
         car_monolithic  — one LLM call on the whole evidence block, but asking
                            for self-contained CAR atoms (default; condition/action/
                            relation) instead of freeform PolicyDSL, composed
                            deterministically like preprocess mode
         preprocess      — NL→logic tree split, one LLM call per atomic clause,
                            deterministic composition into a PolicyUnitEnvelope
       Optional --formalize-repair: after either mode, send the original
       paragraph + composed JSON back to the LLM for validate/repair.
  4. SCENARIO  (Phase 2a) — scenario → premise Expr.
  5. QUESTION  (Phase 2b) — question → conclusion Expr (Answer(Question)).
  6. VERIFY    (Phase 3)  — check  Rules ∧ Scenario ⊨ Answer(Question).
  7. Print a one-line summary vs gold (gold is never shown to the LLM).

Evidence / leakage
------------------
Default Phase 1 input is the **full source document**, not annotator
`evidences`. Those spans are gold evidence that already locate the
answer; using them silently turns ConditionalQA into an oracle-retrieval
task. This revision rejects `oracle-spans` entirely. `--vocab-learn` is also
refused on every split: evaluated runs must use a frozen vocabulary.

Configuration
-------------
All LLM settings are read from the repo root .env file. Supported live
providers: ``gemini`` (Google Gemini API — no OpenAI package), ``ollama``
(local, needs ``openai`` package for the compatible client), or ``openai``.

CLI overrides on top of .env:

  --model NAME        sets GEMINI_MODEL / OLLAMA_MODEL / OPENAI_MODEL; in
                      offline bundle mode records the external model id
  --llm-timeout N     sets OPENAI_TIMEOUT_SECONDS  (seconds, int; shared name)

Minimum .env for Gemini (recommended lightweight cloud path):
  POLICYPROOF_LLM_PROVIDER=gemini
  GEMINI_API_KEY=...
  # or, for Vertex AI with Application Default Credentials (no API key):
  #   GOOGLE_GENAI_USE_VERTEXAI=1
  #   GOOGLE_CLOUD_PROJECT=your-project
  #   GOOGLE_CLOUD_LOCATION=global
  GEMINI_MODEL=gemini-2.5-flash
  OPENAI_TIMEOUT_SECONDS=180
  OPENAI_MAX_ATTEMPTS=1
  POLICYPROOF_LLM_CACHE_ENABLED=false

Minimum .env for Ollama:
  POLICYPROOF_LLM_PROVIDER=ollama
  OLLAMA_MODEL=llama3.1:latest
  OLLAMA_BASE_URL=http://localhost:11434/v1
  OPENAI_API_MODE=chat_completions
  OPENAI_TIMEOUT_SECONDS=180
  OPENAI_MAX_ATTEMPTS=1
  POLICYPROOF_LLM_CACHE_ENABLED=false

Usage
-----
  # Use whatever is in .env:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-N

  # Override model and timeout on top of .env:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-N \\
      --model gemini-2.5-flash --llm-timeout 300

  # Train split:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item train-N \\
      --split train

  # Different answer branch for a multi-answer item:
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-N \\
      --answer-index 1

  # Honest full-document formalization (default):
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-N \\
      --evidence-source document

  # `oracle-spans` is intentionally rejected by this revision.
  python bench/arc_bench.py --base ../ConditionalQA/v1_0 --item dev-N \\
      --evidence-source document

Isolated frontier protocol (car_monolithic only — never one zip of three prompts)
---------------------------------------------------------------------------------
  # Wave 1: emit formalize_car pack ONLY (no scenario/question files in the zip)
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \\
      --emit-phase formalize_car --bundle-dir work/dev-N
  #   equivalent: --emit-bundle work/dev-N
  #   send ONLY work/dev-N_formalize_car.zip  →  fill formalize_car.json

  # Compose atoms → write isolated scenario + question packs with REAL vocab
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \\
      --advance-bundle work/dev-N
  #   two isolated sessions (no shared context):
  #     work/dev-N_scenario.zip  →  scenario.json
  #     work/dev-N_question.zip  →  question.json

  # Wave 3: parse + deterministic gates + SMT (no live LLM; llm_audit=skipped)
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \\
      --consume-bundle work/dev-N
  #   SATISFIABLE_BUT_NOT_ENTAILED stays DEFERRED (no closed-world).
  #   A definite "no" is the primary INVALID finding.

  # Query-guided refinement: preview CAR first, then commit the filled batch.
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \
      --apply-refine-car work/dev-N
  #   fill refine_scenario.json + refine_question.json
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \
      --apply-refine-all work/dev-N
  #   apply-refine-all archives the old generation and immediately emits any
  #   refinement packs justified by the fresh verifier round.

  # Evidence-validated scenario-grounding commit (after a filled dry-run review):
  python bench/arc_bench.py --item dev-N --formalize-mode car_monolithic \
      --apply-scenario-grounding work/dev-N
  #   commits reviewed explicit literals, archives the prior generation, then
  #   runs an ordinary verifier pass without automatically emitting new packs.

Install (Gemini path — no OpenAI, no CUDA):
  cd policyproof && pip install -e ".[gemini]"
"""

from __future__ import annotations

import sys
from pathlib import Path

# The implementation moved to bench/arcbench/ (see its __init__ for the layout).
# This file stays the CLI entry point and the import surface for the other bench
# scripts and tests: every name the old single-file module defined is still
# reachable as ``arc_bench.<name>`` -- reads, monkeypatching and plain assignment
# are forwarded to the module that owns the name (see arcbench/_instance.py).
_BENCH_DIR = Path(__file__).resolve().parent
_BACKEND = _BENCH_DIR.parent / "backend"
# Same sys.path order as before: bench/ first, then backend/.
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
if str(_BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(_BENCH_DIR))

from arcbench import _instance  # noqa: E402

# importlib may already have cached arcbench from a different checkout. Keep
# absolute-path loads bound to the implementation beside this entry point.
if Path(_instance.__file__).resolve().parent != _BENCH_DIR / "arcbench":
    import hashlib as _support_hashlib
    import importlib as _support_importlib
    import importlib.machinery as _support_machinery
    import importlib.util as _support_util

    _support_dir = _BENCH_DIR / "arcbench"
    _support_name = "_arcbench_support_" + _support_hashlib.sha256(
        str(_support_dir).encode("utf-8")
    ).hexdigest()
    _support = sys.modules.get(_support_name + "._instance")
    if _support is None:
        _support_spec = _support_machinery.ModuleSpec(_support_name, None, is_package=True)
        _support_spec.submodule_search_locations = [str(_support_dir)]
        sys.modules[_support_name] = _support_util.module_from_spec(_support_spec)
        try:
            _support = _support_importlib.import_module(_support_name + "._instance")
            # Every helper shares one allocator, so private module names cannot
            # collide when two independently loaded checkouts run together.
            _support._COUNTER = _instance._COUNTER
        except BaseException:
            for _support_key in tuple(sys.modules):
                if _support_key == _support_name or _support_key.startswith(_support_name + "."):
                    sys.modules.pop(_support_key, None)
            raise
    _instance = _support

_INSTANCE = _instance.install(globals())


if __name__ == "__main__":
    # The guard below is the original, verbatim; these names used to be module
    # globals and are now resolved from the loaded arcbench instance.
    main = _INSTANCE.main
    EmitPending = _INSTANCE.EmitPending
    BenchConfigError = _INSTANCE.BenchConfigError
    BenchmarkLeakError = _INSTANCE.BenchmarkLeakError
    try:
        # The maintained benchmark path is the PolicyProof runner above.  Its
        # question stage now uses a structurally narrowed source-backed candidate
        # set plus an independent semantic-link audit; the sealed helper remains available for external
        # adapter experiments but is not a substitute for this runner.
        main()
    except EmitPending as exc:
        # Staged --work-dir: prompt pack written, waiting on a fill.
        print()
        print(str(exc))
        sys.exit(0)
    except BenchConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
    except (ValueError, RuntimeError) as exc:
        print(f"error: refinement/application: {exc}", file=sys.stderr)
        sys.exit(2)
    except BenchmarkLeakError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
