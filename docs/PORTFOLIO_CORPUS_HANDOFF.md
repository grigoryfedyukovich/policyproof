# PolicyProof corpus handoff

Use the pinned baseline, evaluator labels, and cumulative native usage windows in the successor registration. Keep evaluator files out of production worker tasks. The run registration pins the Python execution modules and links to the rejected predecessor. Archive both registrations and retain the predecessor's unresolved dispatch.

```sh
.venv/bin/python -m bench.portfolio_corpus_batch --root RUN preflight BASELINE LABELS
.venv/bin/python -m bench.portfolio_corpus_batch --root RUN plan BASELINE
.venv/bin/python -m bench.portfolio_corpus_batch --root RUN claim BATCH USAGE
.venv/bin/python -m bench.portfolio_corpus_batch --root RUN record BATCH JOURNAL SESSION RAW_REPLY
.venv/bin/python -m bench.portfolio_corpus_batch --root RUN forecast BASELINE USAGE
.venv/bin/python -m bench.portfolio_corpus_batch --root RUN plan-outcomes BASELINE LABELS
.venv/bin/python -m bench.portfolio_corpus_batch --root RUN score BASELINE LABELS USAGE
```

Preflight packs every proposal and the unchanged-outcome scenario. Before any claim, the gate checks that inventory and the registered transport calibration against the cumulative meter. The first two paired production packs provide the in-run cost measurements used to reserve admission and changed-answer assessment work.

A successor may pin `carried-failures.json` exported by `bench.portfolio_corpus_carryforward.failed_proposals`. Only sealed, wholly invalid proposal batches from a stopped registration can be exported. The successor counts their native usage and records their exact request slots as terminal failures. Preflight blocks if a carried slot cannot be reproduced from the frozen inputs. The paired cost projection counts model turns and the cumulative prompt bytes present on each turn, plus a reply allowance.

After a receipt integrity stop, `resume_batches` can export sealed replies and a terminal failure for the completed but rejected delivery. The successor pins this as `resume-results.json`, keeps the rejected reply out of its collector inputs, and counts every predecessor session against the same budget. For an outcome-only successor, pin `resumed_final_sha256` from the predecessor's final ledger. The stopped registration keeps its original unsealed attempt and lock.

After `dispatch_permitted_once`, the coordinator reads `delivery_manifest` and passes the ordered chunk paths and `delivery_mode` to one fresh isolated `gpt-6-luna` worker. The first required proposal batch stays enrolled in the evaluation. Further claims require at least one uniquely identified review with the expected response schema and exact question target. A zero-row stop preserves the sealed first reply and the observed tokens.

For a new corpus run, register `paired_chunks`. Deliver exactly two successive files as separate text bodies in each `functions.exec` response. Make one more call for the final chunk if the manifest has an odd count. Each response body contains at most 8,192 UTF-8 bytes. This example shows one pair:

```javascript
// @exec: {"max_output_tokens": 10000}
const chunks = await Promise.all([
  tools.exec_command({cmd: "cat -- '/absolute/path/to/000.txt'", max_output_tokens: 8192}),
  tools.exec_command({cmd: "cat -- '/absolute/path/to/001.txt'", max_output_tokens: 8192}),
]);
if (chunks.some(chunk => chunk.exit_code !== 0)) throw new Error('Cannot read delivery chunks');
for (const chunk of chunks) text(chunk.output);
```

Return one final JSON object after the last group. If a footer is required, append exactly `\n\n**Next step** test.` including its final period. The coordinator saves the exact first JSON bytes and binds them to the native journal with `record`. For every successful worker, add its actual native session and journal to `USAGE` before another claim. A failed receipt leaves the attempt unresolved and stops the registration.

Seal the first two paired packs and run `forecast` before claiming more. Subsequent production claims retain the independent assessment reserve. Follow `plan` until all production positions are terminal. Use `plan-outcomes` for the independent paired assessment queue, then `score` against the registered evaluator file.
