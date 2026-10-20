# Step 3J — Replay-bound source applicability obligations

**Status:** diagnostic-only; no new policy semantics, gates, claims, certifications or release decisions.

## Why this exists

Step 3H bound all six traces to the correct replay rule IDs. Step 3I confirmed the *encoded* scenario activates every recorded core rule. But that Boolean result is insufficient to establish whether the original policy applies to the real participant, whether an unrepresented domain definition is satisfied, or whether omitted text restricts the action.

Step 3J makes those missing source-level proof obligations explicit. The audit consumes Step 3G/H dossiers and Step 3I sufficiency records, checks their canonical evidence digests and proof-ID agreement, and inventories three distinct obligations:

- **Core source scope completeness:** are governing conditions and exceptions in the original policy present in CAR?
- **Participant/actor binding:** is the actor, beneficiary and recipient in the question/scenario covered by the source rule? This cannot be inferred solely from a generic `other` actor label or pronoun.
- **Each unsupported fragment's relevance:** could this original quoted fragment limit the proof? A domain-defining fragment additionally creates a **source-defined domain membership** obligation.

Syntactic risk cues include source definitions (`you're an agency worker if ...`, etc.), conditions and exceptions, tentative language, and illustrative examples. **These are candidate risk categories, not proofs of relevance or irrelevance.** They do not rewrite scenario facts, infer membership, or change any gate.

## Observed six-report Step 3I result

This was checked against the user-supplied Step 3I result archive, validating the internal evidence hashes (not independently replaying the frozen snapshot):

| Item | Bound core | Unresolved fragments | New scope obligations per mode | Domain/actor obligations | Disposition |
|---|---|---:|---:|---:|---|
| `dev-107` | `r-009` | 4 | 5 | 0 | Remains blocked |
| `dev-136` | `r-007` | 5 | 6 | 0 | Remains blocked |
| `dev-245` | `r-024` | 1 | 4 | 2 | Remains blocked |

Both modes: six reports, 30 unfulfilled obligations. Their identity is content-bound and all records explicitly set `source_applicability_certified=false` and `release_certified=false`.

Most importantly, the `dev-245` original policy includes a definition of agency workers, including modelling agencies and exclusions; the frozen scenario discusses being signed up with a modelling agency. These cannot be silently equated with the rule's actor domain. `has_modelling_agency_found_worker_paid_work` supports a Boolean premise, **not** the full source-defined role without a documented, independently justified semantic bridge.

## Local commands

From the latest repository root (Step 3J installed):

```bash
export PYTHON="$(pwd)/.venv/bin/python"
export EXP="$(pwd)/b0plus-step3d-frozen-replay"

bash scripts/validate_step3j_local.sh --full
bash scripts/run_step3j_frozen_scope_audit.sh "$EXP" \
  --item dev-107 --item dev-136 --item dev-245

cat "$EXP/analysis/step3j/scope_obligations.md"
cd "$EXP/analysis"
zip -qr ~/Downloads/step3j-results.zip step3j
unzip -t ~/Downloads/step3j-results.zip
```

The local command recomputes and verifies the full Step 3I evidence from the unchanged frozen CAR, question, scenario and replay logs before creating new Step 3J reports. It never writes under `frozen/` or `runs/`. The output contains:

- `scope_obligations.json`: item/mode, core, source- and scenario-evidence hashes, exhaustive unresolved obligations;
- `scope_frontier.csv`: compact row-level counts;
- `scope_obligations.md`: research summary;
- Step 3I's intermediate `core_dossiers.json`, `premise_support.json` and supporting reports, recomputed for traceability.

For **inspection of an already-exported Step 3I evidence archive only** (without local frozen data):

```bash
PYTHONPATH="$(pwd)/backend:$(pwd)" "$PYTHON" -m bench.b0plus_step3j_scope_obligations \
  --evidence-zip /path/to/step3i-results.zip \
  --output /tmp/step3j-archive-audit
```

Archive-only analysis checks canonical JSON digests, core IDs, mode alignment, and prerequisite statuses, but **cannot** independently verify the original freeze manifest or replay logs. Local `--root` is preferable. An unbound trace fails closed; for example the older Step 3C replay had an unmatched `dev-245` core and must not be accepted as a Step 3J source-applicability result.

## Acceptance criteria and research next stage

1. All current source and Boolean support hashes agree, and all recorded core rules are bound.
2. Source definitions and exclusions must be distinguished from mere non-normative prose. An agency-worker status definition is potentially material even if it lacks `must` or `may`.
3. No absent fact, role-subtype relation or condition is assumed true from approximate lexical similarity.
4. Every omitted fragment remains a separate unresolved obligation until a defensible source-grounded argument is supplied.
5. **No automatic release**; a completed review is not proof of source completeness. Preserve the current answer gates, especially the complaint-scope protection for `dev-281`.

The next *substantive* research task is to design and validate a typed, source-backed domain/role bridge that can be proved from **independently grounded** scenario predicates rather than inferred from symbol names. For missing scene facts, regenerate only the necessary translations after freezing this diagnostic baseline. Benchmark accuracy cannot substitute for a source-faithful applicability demonstration. Do not scale to the full 285 until the mechanism is validated on synthetic positive/negative domain examples and this diagnostic cohort.
