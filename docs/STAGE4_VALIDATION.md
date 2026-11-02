# Stage 4: restored utilities and reproducible grounded experiments

**The complete repository suite passes: 2,668 passed, 2 skipped, zero failures
and zero collection errors.** All 2,452 previously passing tests still pass;
the same two skips remain. The 15 previous failing tests now pass, and all 11
previous collection errors are resolved without editing existing assertions.

This cumulative snapshot preserves every stage-3 repository path and every
existing historical profile. It restores three missing benchmark utilities and
adds a fresh grounded-campaign coordinator, independent solver-stage reexecution,
and exact original/refactor paired replay. A separate fresh Astra campaign uses
these tools; this code-validation report does not claim new model accuracy or
reproduction of the inherited 44-correct/4-wrong peak.

## Repository regression result

| Check | Stage 3 | Stage 4 |
| --- | ---: | ---: |
| Passed tests | 2,452 | **2,668** |
| Failed tests | 15 | **0** |
| Collection errors | 11 | **0** |
| Skipped tests | 2 | **2** |
| Existing passing/skipped identities preserved | — | **2,454** |
| Existing failed tests fixed | — | **15** |
| Existing collection errors resolved | — | **11** |
| Unexpected result changes | — | **0** |

The full run used `pytest --continue-on-collection-errors` and completed in
823.11 seconds according to pytest. The surrounding runner took 825.76 seconds,
including its source-inventory checks. All 345 registered Python/configuration
source files remained unchanged during that run. The JUnit identity comparison
allows only the documented missing-utility fixes and new passing tests. It does
not hide intentional changes by calling every old failure an unchanged result.

The pass count increased by 216: 15 repaired existing tests, 134 tests newly
collected after the missing imports were restored, and 67 newly added tests.
The two pre-existing skips and their causes are preserved.

One subsequent import-block whitespace correction affected a newly added test
file only. Its parsed Python AST was identical before and after; the evidence
records both hashes. No runtime source changed. Ruff passes on all 13 added
Python files.

During development, one targeted paired-controller test correctly refused to
continue when another agent changed benchmark source concurrently. Its original
failure log is retained. The final full-suite run used stable source and passed
that same existing test. Earlier lint findings and their final clean checks are
also retained rather than erased.

## Preservation and selectable behavior

All **698 stage-3 paths** remain. Of those, **696 files retain identical bytes**.
The only existing paths changed are the required root `msg.txt` and the expanded
profile registry. Their stage-3 bytes are retained under `profiles/history/`.
No path was removed or renamed, so this stage has no `rem.txt`.

The five existing profile definitions and all their source-manifest descriptors
remain identical. Their runtime identities are unchanged:

| Existing profile | Files | Inventory SHA-256 |
| --- | ---: | --- |
| `legacy-arc-033` | 641 | `e9014d14ecf654a4a4171d712303ffff3bdb2baa45144846c25af4ebd533a5ce` |
| `solver-first-033` | 641 | `d068952f1b158b408fe0625d009385c43cc602915be97dd8be8b7b3b9fc3ac24` |
| `grounded-034` | 648 | `c494a7d56eed1ece32eb80b1ae10b13b6d3aea4df205bad8fea45311246df4bd` |
| `shared-program-composite-038` | 654 | `f73000afa1ee0d5406e737738c726289862e1014c946b2ca673fbdb090902232` |
| `signed-target-composite-039` | 661 | `0bc0aa36b8e187330c18929527185a6445b71af4aee560a89770d6c1e08a501d` |

Five new optional `-with-tools` profiles add only the three restored utility
files. Existing defaults remain selectable; no feature is deleted to introduce
a new mode. The new campaign additionally exposes `pool=all` or `pool=latest`
and the original grounded refinement budget of 2 through 5.

The 0.12.38 and 0.12.39 profiles retain their explicit composition qualification:
the supplied overlays are exact, but the intervening complete source releases
were not available. Adding utilities does not manufacture historical release
provenance or permit editing a saved source fingerprint.

## Three missing utilities restored

These files were absent from every provided archive. They are new compatible
implementations based on existing tests, callers and runbooks, rather than
claims of recovered historical bytes.

| Utility | Behavior restored | Targeted result |
| --- | --- | ---: |
| `summarize_bench_logs.py` | Ordinary verdict summaries and historical diagnostic fields; process errors and previews cannot create commitments | 15 diagnostic/safety tests, plus 2 generality controls passed |
| `make_heldout_split.py` | Label-independent salted ID partition, exclusions, stable membership and exclusive manifest creation | 17 passed |
| `restore_refinement_round.py` | Read-only preview, stale-plan refusal, verified backups, archived-generation restoration and artifact retirement | 19 passed |

The new partition algorithm has an explicit identifier. Existing historical
split manifests must be preserved; their old mapping cannot be reconstructed
from unavailable code. Recovery requires explicit `--apply`, preserves the
source round and controller history/budgets, and retains a backup if a multi-file
installation is interrupted. Older logs without subprocess receipts remain
marked as having an unknown exit status.

## Fresh campaign and independent replay

The campaign uses an actual completed fresh initial generation as stage 0,
a separately completed calibration as stage 1, and native grounded rounds 2
and 3 by default. Thus the default is **one initial generation plus three
refinements**. An empty pre-generation snapshot is not counted as a model check.

Registration binds the public cohort, source profile, operator-source hashes,
pool choice and complete budget before model requests. Every first response is
retained. Invalid-schema dictionaries reach native rejection; invalid JSON or
envelopes remain recorded and block transport without replacement. Distinct
initial and calibrated formulas retain their origins. Missing/retired pools
receive no invented refinement request.

Before grounding, independent read-only reexecution must verify both solver
stages. This closes a gap in the historical grounded controller, whose imported
history checks establish hashes/cohort membership but do not recompute those
earlier decisions. The auditor reconstructs the original native requests and
runs `advance` only on a temporary copy of the checkpoint. Complete diagnostics,
including SAT witnesses and cores, must match exactly.

| New validation group | Result |
| --- | ---: |
| Fresh campaign lifecycle and integrity | **8 passed** |
| Independent solver-first reexecution and tampering controls | **9 passed** |
| Exact paired replay and no-active stopping | **9 passed** |
| Optional tools profiles and historical-byte preservation | **2 passed** |

The campaign fixture contains two deterministic synthetic cases and eight first
responses over four stages. Six responses are accepted and two deliberately
invalid dictionaries are retained and rejected. This validates lifecycle and
accounting; it is not model accuracy evidence.

## Actual original-source parity check

The completed synthetic campaign was replayed against the actual supplied
original `policyproof-main.zip` plus the supplied 0.12.34 overlay. Every issued
ZIP member must match before reusing the exact returned ZIP bytes. Seed/pool
choices are reconstructed independently in the original runtime.

| Paired validation | Result |
| --- | ---: |
| Whole-cohort stages matched | **4** |
| Initial generations / refinements | **1 / 3** |
| Requests compared | **8** |
| Exact first responses replayed | **8** |
| Accepted / rejected responses | **6 / 2** |
| Native file comparisons | **67** |
| Native invocations | **20** |
| Substantive differences | **0** |
| Model calls / evaluator reads | **0 / 0** |

Original source and recorded inputs remained unchanged. Only necessary external
history `source_path` relocation is recorded; frozen bytes, native histories,
SAT witnesses and cores are not normalized away. A separate all-invalid fixture
also matched its two actual stages and one refinement, reproduced the empty
active pool, and created no fictional stage-2 freeze.

The original and refactored native fingerprints agree:

- Solver-first:
  `ac9b325eed36bcf5aae54c806687ab99ce5eef19b86c43c4b31beef25a431702`
- Grounded refinement:
  `bf6ee1891bcc3986a14bcaa5f516b88a4c26e40e1830f88f3a3e7f5e6c2b47cf`

## Fresh Astra measurement and historical limits

A separate preregistered campaign includes all 285 official ConditionalQA
development cases and all 59 associated full policy documents. It uses isolated
`gpt-6-astra` subagents, one fresh first reply per native request, and no
cross-stage response cache. The original implementation will replay the same
first replies for a controlled implementation comparison. Provider settings that
are not exposed are recorded as unavailable.

The fixed sequence has up to 1,140 fresh replies: 285 initial generations,
285 calibration attempts, and at most 285 requests in each of two grounded
rounds. Actual per-case attempted and accepted refinements are reported from the
journals. Evaluation occurs after the fixed sequence and independent checks;
no score is asserted by this code-validation document.

The inherited peak remains **44 correct / 4 wrong / 48 answers on 106
unconditional binary cases after three refinements**. Its original operator
checkpoint and response/pool chain were not found among the supplied artifacts.
The fresh campaign can measure the restored method and compare implementations.
It cannot be described as exact replay of that unavailable historical run.

All formula answers remain provisional interpretations. The conditional binary,
other-answer-type and unanswerable cases must remain separate from the primary
unconditional confusion table. Deterministic replay demonstrates behavior on
the recorded responses; it does not promise identical stochastic outputs from
independent fresh model calls.

## Evidence and usage

The companion validation evidence archive retains:

- `stage4-pytest.xml`, its complete log, execution/source-inventory record and
  the stage-3/stage-4 identity comparison.
- `source-invariants.json`, the clean final Ruff output and the AST-identical
  post-suite whitespace-change record.
- Every targeted utility/campaign/replay test log and JUnit report, including
  the disclosed development-time failures.
- Complete deterministic synthetic campaigns, original-source replay receipts,
  per-stage parity reports and the no-active terminal fixture.

Use `docs/RESTORED_BENCH_TOOLS.md` for the optional utility profiles and
`docs/FRESH_GROUNDED_CAMPAIGN.md` for the coordinator, independent reexecution,
first-response contract and exact paired replay commands. Earlier cumulative
source snapshots and experimental evidence remain available unchanged.
