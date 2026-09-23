# Frontier bundle — isolated phases, compose between waves

One zip of three prompts is **not** a cheaper version of this protocol.
It is a different, leakier experiment. Isolation is which files exist in
the session, not what an `INSTRUCTIONS.md` asks the model to ignore.

## The only sequence that works

```
emit-1  →  frontier fills formalize only
advance (compose, no SMT yet)
emit-2  →  frontier fills scenario only   (real vocabulary)
emit-3  →  frontier fills question only   (real sinks / rules)
consume-final (gates + SMT)
```

emit-2 and emit-3 can be one wave (two separate API calls, no shared
context). They do not depend on each other — only on the composed module.

## Commands

```bash
# Wave 1 — formalize_car pack ONLY
python bench/arc_bench.py --item dev-0 --formalize-mode car_monolithic \
  --emit-phase formalize_car --bundle-dir work/dev-0
# equivalent: --emit-bundle work/dev-0
# send ONLY work/dev-0_formalize_car.zip  →  fill formalize_car.json

# Compose atoms, then emit isolated Phase 2 packs with real vocab / sinks
python bench/arc_bench.py --item dev-0 --formalize-mode car_monolithic \
  --advance-bundle work/dev-0

# Wave 2 — two isolated model sessions (no shared context)
#   work/dev-0_scenario.zip  →  scenario.json
#   work/dev-0_question.zip  →  question.json

# Wave 3 — parse + deterministic gates + SMT (no live LLM)
python bench/arc_bench.py --item dev-0 --formalize-mode car_monolithic \
  --consume-bundle work/dev-0
```

`--advance-bundle` is the piece one-shot can never do: coerce atoms →
`compose_envelope_from_atoms` → `diagnose_policy_unit` →
`infer_outcome_symbols` → `policy_vocabulary`, then write Phase 2 prompts.

## What each step is allowed to contain

| Step        | Model sees                                              | Must not see                           |
| ----------- | ------------------------------------------------------- | -------------------------------------- |
| 1 Formalize | full policy text + CAR schema                           | scenario, question, gold, item id, URL |
| 2 Scenario  | scenario + compiled policy_vocabulary                   | question, gold, id/URL                 |
| 3 Question  | question + outcome candidates + governing rules + vocab | scenario, gold, id/URL                 |

Step 1's zip is only `formalize_car.prompt.txt` + empty `formalize_car.json`.
Not the other prompts, not an `INSTRUCTIONS.md` that lists the QA pair.
Metadata (`item_id`, URL, title) stays in `manifest.json` on disk, never
in the file you send.

## Consume policy

- Hard-fail unless `--formalize-mode car_monolithic`.
- Refuse if `formalize_car.json` is missing/unfilled.
- Refuse if a `*.prompt.txt` sha256 ≠ the hash stored at emit/advance.
- Do not overwrite a filled `*.json`.
- `_extract_json_value` on each fill (markdown fences ok).
- LLM semantic audits are **skipped** (`llm_audit=skipped`). The
  deterministic audit still runs. Do not stub `supported: true`.
- Repair hops abstain rather than inventing a fourth fill.
- `EmitPending` exits cleanly (0) so a fill can be written offline.

## Remaining limits

- Still not a cryptographic sandbox: a model could be given the wrong
  file. The harness can only isolate what it writes into each prompt.
- Repair remains a fourth hop, or you abstain on schema failure (prefer
  abstain).
- Don't mix these traces with live Gemini/Ollama numbers unless the
  prompts and payloads are byte-identical to `_raw_call`.
