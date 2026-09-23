# Frontier bundle — separate files per phase

## Idea

- Each task has its **own** `*.prompt.txt` (policy, scenario, question are **not** merged).
- Each answer goes in the matching `*.json`.
- `INSTRUCTIONS.md` tells the model: read those files, write those outputs.

## Commands

```bash
# 1) Emit
python bench/arc_bench.py --item dev-0 --formalize-mode car_monolithic \
  --emit-bundle work/dev-0

# 2) Upload work/dev-0_bundle.zip to a frontier model with:
#    "Follow INSTRUCTIONS.md. Read each *.prompt.txt and write JSON
#     into the matching *.json. Do not merge tasks."

# 3) Consume
python bench/arc_bench.py --item dev-0 --formalize-mode car_monolithic \
  --consume-bundle work/dev-0
```

## Pack contents

| File | Role |
|------|------|
| `INSTRUCTIONS.md` | Master: read prompts, write outputs |
| `formalize_car.prompt.txt` | Policy formalize only |
| `scenario.prompt.txt` | Scenario only |
| `question.prompt.txt` | Question only |
| `formalize_car.json` | Model output |
| `scenario.json` | Model output |
| `question.json` | Model output |
| `manifest.json` | Metadata |
| `*_bundle.zip` | Uploadable pack |
