# Policy disagreement development workflow

The host authoring interface constructs typed rules and citations from declared inputs and literal excerpts. It recovers one unambiguous formatting error when possible and records what changed. The saved response and any separate correction remain traceable. Clause identifiers address the exact decoded source used for validation.

## Recover and stage SARA development inputs

Use a PolicyProof checkout with the locked runtime dependencies and the saved frozen SARA S2 policy packets, lock, and scoring receipts under `evidence/statutory-sara-s2`. Run all of these commands with fresh output paths.

```console
PYTHONPATH=backend python -m bench.policy_disagreement.sara audit evidence/policy-disagreement/sara-recovery.json
PYTHONPATH=backend python -m bench.policy_disagreement.sara stage evidence/policy-disagreement/sara-packets
```

The audit reports policy eligibility and retains the original case outcomes. A newly admitted policy has no case-level result until its cases are mapped and scored. The staged development packets bind the original and revised authoring interfaces at the same first-attempt settings. The revised interface supplies stable clause IDs and a declared policy schema. It also records development vocabulary requirements for section 63 derived from the exposed cases. These exposed SARA cases are development material.

## Freeze and score offline alternatives

The freeze requires the saved Cedar C3 source packets and terminal captures, the prior SARA section 68 development candidate, and the reviewed Cedar desk control. Scoring also requires the Cedar C2 reference and official native replay receipts.

```console
PYTHONPATH=backend python -m bench.policy_disagreement.study evidence/policy-disagreement/mutation-study
PYTHONPATH=backend python -m bench.policy_disagreement.evaluate evidence/policy-disagreement/mutation-study evidence/policy-disagreement/mutation-score.json
```

The first command enumerates typed local edits and groups them by decision behavior over the registered finite domains. SMT solves the XOR of each representative decision and the original, then selects the lowest feasible values in the registered field order. A separate interpreter replays the assignment and supplies an exhaustive-enumeration comparison. A seeded uniform sample is drawn independently of the oracle. The freeze records both scenarios, presentation order, and the reserved assignments once per pair. Timing observations are stored separately from the reproducible manifest.

The second command opens the independent references and measures original errors exposed by the frozen scenarios, along with corrections and regressions that would follow from taking the alternative. It excludes both displayed scenarios from the reserved comparison. Counts use policies and families as their units, with Cedar signed-request changes kept separate. These development checks measure scenario quality and potential repairs. Reviewer performance requires a separately registered comparison.
