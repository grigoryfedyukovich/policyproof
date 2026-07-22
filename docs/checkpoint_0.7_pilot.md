# PolicyLogicBench pilot v0.1

## Dataset

The checkpoint includes a content-addressed pilot manifest selected from the existing local synthetic corpus:

- 600 user-query cases;
- 1,800 stored translator outputs;
- 720 gold claims;
- 6 policy domains, 100 cases per domain;
- 480 clean single-claim cases and 120 clean multi-claim cases;
- 240 `VALID`, 240 `INVALID`, 120 `IMPOSSIBLE_PREMISES`, and 120 `SATISFIABLE_BUT_NOT_ENTAILED` gold findings.

## Release checks

The runner verifies:

1. corpus and manifest hashes;
2. every selected translator output's declared intake behavior;
3. exact redundant-translation alignment status;
4. exact solver finding for every gold claim;
5. binary soundness and false-positive gates;
6. per-finding exact accuracy and internal-error absence.

## Checkpoint run

The stored report in `evals/pilot/v0.1/report.json` records:

- intake contract rate: 1.000;
- alignment exact rate: 1.000;
- exact finding accuracy: 1.000;
- false positives: 0;
- 95% soundness lower bound above 0.99;
- release gate: passed.

This is a deterministic synthetic benchmark, not a live-model or real-world policy result.
