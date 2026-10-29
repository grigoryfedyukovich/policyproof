# Refinement candidate validation — 0.12.31

- Complete release suite: **2,424 passed, 2 skipped**, zero failures/errors.
- 29 new refinement controls cover repair scheduling, retained uncertainty,
  gap ledger coverage, phase citations, structural/semantic limits, post-review
  rebinding, source-backed positive recovery, exact replay, parent tamper refusal
  and multiple child generations without task/result collisions.
- Modified/new Python modules pass Ruff lint and formatting checks.
- The same 336 original receipts are retained. The child has no new model replies.
  It reuses 59 initial source reviews and 95 question bindings under exact complete
  request hashes; one rejected scenario first reply is explicitly re-evaluated.
- All 209 public tasks are checked against the private request store, request
  hashes and blank response envelopes. Source revision payloads contain full
  sources and typed question demands, with no scenario context or evaluator data.
- Original 0.12.30: 267 ABSTAIN/18 ERROR across 285; 0% committed coverage on 106
  unconditional items. Citation-only replay: 2 TP/95 ABSTAIN/5 ERROR/4 CONDITIONAL
  on the same 106; 1.89% coverage. Both fail qualification.
- The new agenda workflow remains unmeasured. Reuse is an adaptive child
  experiment, not a new held-out or fresh single-attempt model evaluation.

The initial suite diagnostics lacked optional SDK/test-environment dependencies;
the complete release run used an isolated environment with installed dependencies,
including SOCKS transport support required by the host proxy. No tests were
weakened or removed. Exact runtime, complete XML/logs and diagnostics are included
in the private evidence, not the code ZIP.

Release controller fingerprint: `215661cd109ba3d0c5f13b85291cfdb848d7bb6b25369351155f6c7776420774`.

The skipped checks require external leak-corpus or optional real replay inputs;
they are not substitutes for the completed local suite or the frozen corpus run.
