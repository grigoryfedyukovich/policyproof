# Isolated frontier protocol (`car_monolithic` only)

Isolation is **which files go in the upload zip**, not a request to ignore siblings.
Never upload the bundle directory or more than one zip to the same model session.
There is no `INSTRUCTIONS.md`.

## Commands

```bash
# Wave 1 — formalize only (no scenario/question in the zip)
python bench/arc_bench.py --item dev-0 --formalize-mode car_monolithic \
  --emit-bundle work/dev-0
# equivalent: --emit-phase formalize_car --bundle-dir work/dev-0
# upload ONLY work/dev-0_formalize_car.zip  →  fill work/dev-0/formalize_car.json

# Compose atoms, then emit isolated Phase 2 packs with compiled vocab/sinks
python bench/arc_bench.py --item dev-0 --formalize-mode car_monolithic \
  --advance-bundle work/dev-0
# session A: upload ONLY work/dev-0_scenario.zip  →  fill scenario.json
# session B: upload ONLY work/dev-0_question.zip  →  fill question.json

# Wave 3 — parse, deterministic gates, SMT (no live LLM; llm_audit=skipped)
python bench/arc_bench.py --item dev-0 --formalize-mode car_monolithic \
  --consume-bundle work/dev-0
```

## What each zip contains

| Zip | Prompt | Fill |
|-----|--------|------|
| `work/dev-0_formalize_car.zip` | policy text + CAR prompt + exact JSON Schema generated from live `AtomListEnvelope` | `formalize_car.json` |
| `work/dev-0_scenario.zip` | scenario + compiled vocabulary | `scenario.json` |
| `work/dev-0_question.zip` | question + outcome sinks/rules | `question.json` |

Each zip is `{phase}.prompt.txt` + a **placeholder** `{phase}.json`. Prior fills stay on disk and are not packed.

On-disk extras (`OPERATOR.md`, `manifest.json`, sibling prompts) are for the operator/script. Do not send them to the model.

## Rules

- `--formalize-mode car_monolithic` is required.
- Fill JSON only (no markdown fences). Prompt hashes must still match at consume.
- Gold lives in the dataset; it is never in a prompt or zip.
- Consume skips LLM semantic audits (`llm_audit=skipped`); the deterministic audit still runs.
- `SATISFIABLE_BUT_NOT_ENTAILED` stays DEFERRED. A definite negative answer is the primary `INVALID` finding; there is no separate dual-check verdict path.
