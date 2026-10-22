# PolicyProof 0.12.8: CAR source alignment

Date: 2026-10-22. Cumulative base: delivered 0.12.7.

## Outcome

All 285 submitted CAR fills now pass strict advancement. The six failures were
`dev-42`, `dev-43`, `dev-44`, `dev-45`, `dev-60` and `dev-61`. Every submitted
CAR and prompt remains byte-for-byte unchanged. The scenario/question prompts
for the 279 previously successful items are byte-for-byte unchanged.

This checks CAR advancement and preservation of existing dependent tasks. It is
not a TP/TN measurement: the new scenario/question fills have not been supplied
or scored. Citation integrity does not certify source completeness or meaning.

## Reproduced cause

All six items use the same policy and identical CAR. Source unit `u0092` contains
the sentence about recommending someone for a posthumous award. Atom 75 quotes
it exactly, including a non-breaking space (U+00A0) after the dash. The old runner
emitted that raw source into the CAR prompt, then checked the reply against the
document intake's NFKC-normalized source, which has an ordinary space (U+0020).
That produced one nonverbatim-citation error and the unreferenced-unit warning.

| Supplied input | SHA-256 |
|---|---|
| Policy text in all six prompts | `2812b07af832025fa5c8c69a14e9797059ccc9b15ecb1b669e4b05c827665b3b` |
| CAR JSON in all six packs | `c7c85de9a09483747bb2e35648f938d05d4d126c670c0bf02eafb1ba39090dbe` |

The filler quoted the supplied text correctly. No citation or rule refill is
needed for this issue, and disabling strict preflight is unnecessary.

## Scoped change

New CAR emission uses the existing document normalizer. Legacy advance,
consume/replay and refinement validation use `app.llm.source_alignment` to:

1. Read the exact saved CAR prompt and require that its source normalizes to the
   active policy source.
2. Verify original quote membership and explicit source offsets before mapping
   citation metadata into normalized coordinates.
3. Preserve all semantic fields and both supplied files. Record source hashes
   and each metadata projection in `car_source_alignment.json`.
4. Run the existing strict schema/citation checks and composition on that view.

No general text replacement is applied to CAR semantics. Conditions, actions,
modalities, relation direction, references and unknowns are unchanged. Invalid
original evidence is not rescued by normalization. A different policy, wrong
offsets or an unsupported normalization boundary is rejected rather than guessed.
The compiler, solver, release gates and scoring rules are unchanged.

## Validation

| Check | Result |
|---|---|
| Strict advancement before fix | 279/285; the reported six failures reproduced |
| Strict advancement after fix | 285/285 |
| Legacy citation projections | One source-quote projection in each of the six; zero in the other 279 |
| Submitted input preservation | All 570 CAR/prompt files retain their SHA-256 |
| Existing Phase-2 prompt preservation | All 279 scenario/question pairs unchanged |
| Complete test suite | 1,620 passed; 2 optional checks skipped |
| New focused checks | 11 passed, including actual CLI advance/consume and strict rejection |
| Clean extracted ZIP | Focused alignment, scope, target and CLI tests passed |
| Scoped Ruff and Python compilation | Passed |
| Pinned source/proof replay | 6 reports; 26 reviewed obligations; 13 anchors; zero certifications/releases |
| Frozen branch challenge | 5 conditions checked; zero certifications |

The optional skips require an external prompt-leak corpus and a real semantic
sensitivity cohort. They are not counted as passes. The focused checks cover
NBSP, NFKC length changes, combining accents, CRLF, shared-condition evidence
offsets, source immutability, policy mismatch and invalid/nonverbatim evidence.
`advance_validation.json` records every item, hashes and before/after outcomes.

The uploaded archive contains 285 isolated prompt/reply pairs, without original
manifests, model receipts, scenario/question fills or run logs. Validation
reconstructed manifests from the emitter and preserved the supplied prompt/reply
bytes. Scenario/question inputs came from the previously reconstructed normalized
public corpus because the original corpus JSON is absent. All 285 policies in
this cohort occupy one normalized source span; that was asserted before advance.
The six old failures were also reproduced through the original 0.12.7 CLI.
The cohort comparison used the original 0.12.7 runner and the new runner with the
same unchanged schema, preflight and composition services. No model generation,
fresh browsing, gold-conditioned repair or answer scoring was performed.

## Continue the existing 285-item run

Use the complete `policyproof-0.12.8-source-alignment.zip` repository. Install its
dependencies as usual, then run the existing advance command directly against
each of your six stopped bundles, using the same original corpus:

```bash
python3 -m pip install -e '.[dev]'
python3 bench/arc_bench.py --base "$PP_BASE" --item "$PP_ITEM" \
  --formalize-mode car_monolithic --advance-bundle "$PP_BUNDLE" \
  --car-preflight strict
```

Do not re-emit a CAR pack over a filled legacy bundle: a changed normalized
prompt can invalidate its old fill. Keep the existing 279 Phase-2 task pairs.
For the six remaining items, fill the newly emitted scenario and question ZIPs
in separate fresh sessions, then return each filled JSON to its bundle. The
supplied recovery archive also contains those six reconstructed bundles and
12 isolated Phase-2 ZIPs. It is a transport archive, not a single filling task.

Record the filling model's displayed name/version in your experiment log; this
is separate from `translator_id`. If it was not retained, use `not recorded`.
Do not guess a model ID, change the closed CAR schema or refill for provenance.
The reconstructed manifests leave external-model provenance unknown.

None of these 285 CARs uses explicit `scope_definitions`/`scope_refs`. Inline
Boolean conditions remain valid, so this does not require another batch refill.
It also means this cohort does not directly measure explicit shared-condition
reuse. Its eventual accuracy results will measure the fills actually supplied.

`msg.txt` contains the single commit line: `Align CAR citation evidence with
normalized policy sources`. No files are removed or renamed.
