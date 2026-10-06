# Step 24: consolidation, source-native lineage, and held-out evaluation

## Status

Step 24 is a consolidation/upstream-correction step. It does **not** add an
`--apply-policy-release` command and does not persistently relax the unsupported-policy
overlap gate.

The independent Step-23 audit identified four problems that materially change the
roadmap:

1. Step-23 provenance mostly compared compiler metadata with metadata derived from
   the same CAR atom, so it detected mapping drift rather than source faithfulness.
2. Step 22's semantic review of the load-bearing core had dropped out of the
   Step-23 release condition.
3. The known controls (`dev-28`, `dev-132`, `dev-6`, `dev-204`, `dev-244`,
   `dev-245`) were selected after their outcomes were known, so reproducing those
   labels is development evidence, not held-out evidence.
4. Repeated fail-closed refinement phases were increasing complexity while
   discarding correct answers, so another prompt phase was not justified.

Step 24 addresses those issues directly.

## Measured Step-23 checkpoint

The Step-23 dry run kept the ordinary committed benchmark unchanged, as expected.
Among the 24 Step-21 materiality-release candidates:

- deterministic provenance was trusted for 9 items;
- target fidelity was `faithful` for 12 items;
- the combined Step-23 preview released 6 items.

On the binary subset, only `dev-6` and `dev-204` were released. Both were pre-gate
TPs. The known unsafe controls `dev-28` (pre-gate FN) and `dev-132` (pre-gate FP)
remained blocked. If those two binary releases were applied in isolation, the
committed binary state would move from `TP=10 FP=2 TN=1 FN=0` (11/13 correct) to
`TP=12 FP=2 TN=1 FN=0` (13/15 correct).

This is **not** treated as unbiased evidence for Step 23 because these examples were
used while designing the gate. Step 24 therefore does not apply those releases.

## 1. Upstream action-scope correction

The initial CAR safeguard now rejects action labels that still contain policy scope
that belongs in a condition, guard, or exception. In addition to the existing
`if/when/unless/only if/subject to` cases, it catches:

- `apart from ...`;
- `other than ...`;
- a new clause after `-`, `–`, `—`, `:`, or `;` beginning with `only`, `unless`,
  `except`, `because`, `if`, `when`, `provided that`, or `subject to`.

This moves the two motivating failure shapes upstream:

- `hand over management ... - only the Court ...` is no longer accepted as one
  clean action identity;
- `claim AIA ... apart from cars` is no longer accepted as an unconditional action
  with the restriction swallowed into its label.

The safeguard fails closed: it retains the exact source unit as unsupported rather
than guessing how to split the clause.

## 2. Compiler-native source lineage

Rules produced by the monolithic CAR compiler now record:

```text
source_atom_index
source_quote
source_transform
provenance.start / provenance.end
```

`source_quote` is an exact substring of the source span, and the recorded inclusive
`start:end` coordinates must reproduce that quote. `source_atom_index` identifies
the originating CAR record; `source_transform` records the deterministic compiler
transformation (for example `car:enables`). These fields are provenance metadata and
are excluded from the logical semantic hash.

The proof-lineage audit now fails closed unless every load-bearing rule has:

1. an exact current CAR atom index;
2. matching CAR/compiler relation and modality metadata;
3. an exact source quote;
4. a source span that reproduces that quote in the current policy text; and
5. an explicit compiler transformation lineage.

This answers the independent audit's main provenance criticism: lineage is now tied
to the source text, not only to compiler-internal names.

## 3. Core semantic faithfulness is load-bearing again

Step 24 reuses the existing `core_check` phase instead of inventing a new prompt.
For any item whose materiality review would fully release the unsupported-policy
gate, the refinement router requests `core_check` even when the proof has no
structural risk reason.

A core is source-semantically trusted only if:

- every current load-bearing policy rule has a review;
- every review verdict is `faithful`;
- every review cites an exact policy substring; and
- the reviewer returned the current CAR atom list unchanged.

`revise`, `uncertain`, missing evidence, a missing rule review, or changed CAR atoms
all fail closed.

The consolidated dry-run condition is therefore:

```text
materiality gate released
AND compiler/source lineage trusted
AND target structure trusted
AND every load-bearing core rule source-semantically faithful
```

No component is allowed to stand in for another.

## 4. Target checking is consolidated and deterministic

Step 24 retires the separate Step-23 `refine_target_fidelity` runtime. The archived
helpers remain readable for experiment history, but current refinement rounds no
longer emit new target-fidelity packs.

The release preview instead performs a narrow deterministic structural check. A
query target must belong to a source-backed action family, and the base action must
not still contain embedded condition/exception/restriction syntax. General
natural-language equivalence remains the responsibility of the ordinary question
translator/refinement path; Step 24 does not add a second target-equivalence model.

This reduces prompt count and prevents a single extra LLM review from becoming the
main proof-trust guarantee.

## 5. Current runtime behavior

Step 24 remains dry-run-only. When all prerequisite materiality reviews are present,
the log reports:

```text
Proof provenance: ...
Target structure: trusted=...
Core semantic faithfulness: trusted=...
Materiality + consolidated trust dry-run:
    lineage=...;
    target_structure=...;
    core_semantic=...;
    release_allowed=...;
    preview_verdict=...
```

The preview is also written to:

```text
consolidated_trust_preview.json
```

No live policy-overlap gate is changed.

## 6. Held-out evaluation protocol

The six repeatedly inspected controls and every item used to tune Steps 21--24 are
now **development examples**. They must not be counted as fresh evidence for the
final release classifier.

Before another gate-design change, freeze the code and create an immutable split
manifest. Prefer an official training/development split when the source benchmark
provides one. If only one local evaluation pool is available, create the partition
once with a stable hash of the opaque item identifier and commit the manifest before
looking at labels or Step-24 outcomes.

Recommended protocol:

1. **Development/calibration set**
   - includes all previously inspected/tuned items;
   - may be used to debug lineage and upstream formalization;
   - never contributes to the final gate-performance estimate.
2. **Held-out evaluation set**
   - item membership fixed before inspecting Step-24 preview outcomes;
   - run once after the acceptance rule is frozen;
   - no item-specific fixes after results are revealed.
3. **Report the gate as a classifier** over conclusive pre-gate proofs:
   - released-correct;
   - released-wrong;
   - blocked-correct;
   - blocked-wrong;
   - release precision = released-correct / all released;
   - release recall = released-correct / all correct release opportunities;
   - exact binomial/Wilson confidence intervals for precision and recall.
4. **Compare against a deterministic baseline** using only source-backed target
   structure, exact compiler/source lineage, and no core-risk flags. If the LLM
   `core_check` adds no measurable held-out value, remove it from the release path.
5. **Do not tune on the held-out result.** A failed held-out run means the mechanism
   stays research-only; it does not trigger another item-specific gate.

## 7. Roadmap

The immediate next experiment is not an apply command. It is:

```text
rebuild/re-run with Step-24 source lineage
        -> fill only materiality + existing core_check packs
        -> obtain consolidated dry-run previews
        -> freeze acceptance rule
        -> run the pre-registered held-out evaluation
```

Only if the held-out release classifier shows no unsafe releases at a useful level
of coverage should a persistent query-local release command be considered.

### Split-manifest helper

The repository includes `bench/make_heldout_split.py`. It hashes item IDs only and
never reads answer labels. Example:

```bash
python bench/make_heldout_split.py \
  --base ../ConditionalQA/v1_0 \
  --split dev \
  --heldout-fraction 0.30 \
  --salt policyproof-step24-frozen-v1 \
  --exclude-from-heldout dev-28 dev-132 dev-6 dev-204 dev-244 dev-245 \
  --output bench/step24_split_manifest.json
```

Commit the resulting manifest before inspecting held-out Step-24 outcomes. The salt
hash is stored in the manifest so accidental repartitioning is visible.

<!-- step24-2026-10-06-controlled-car-commit -->
## Controlled frontier/commit checkpoint — 2026-10-06

The post-sanitization frontier contained 86 current packs: 14 core checks,
7 CAR reviews, 19 policy-materiality reviews, 41 question reviews, and
5 scenario-grounding reviews. The seven CAR reviews produced four semantic
no-ops and three real CAR changes (`dev-3`, `dev-236`, `dev-255`). After fresh
Phase-2 rebuilds were filled, all three complete batches were committed.

All three adaptive post-commit runs still abstained. This is important negative
evidence: the current frontier is no longer dominated by straightforward CAR
omissions.

- `dev-3` remains blocked by an open scenario input for severe disability / vaccine
  causation plus strict unsupported-overlap gates.
- `dev-236` now exposes a verifier-relevant scenario-grounding candidate; grounding
  should be tested before another generic CAR rewrite.
- `dev-255` asks for a factual status (`is this person an agency worker`) for which
  the normative-heads-only policy vocabulary has no equivalent outcome symbol.
  Under the current fragment, abstention is the expected safe behavior.

No new release rule or new LLM review phase is justified by these three cases.
The Step-24 acceptance design remains frozen. The next decision point is the
ordinary full-corpus measurement after the current manifest-defined state has
stabilized.

### Roadmap after this checkpoint

1. Regenerate the active frontier from live bundle state; do not use historical
   ZIP filenames as a work list.
2. Do not immediately refill the new adaptive `dev-3` / `dev-236` CAR packs merely
   because `--apply-refine-all` emitted them.
3. Process only reviews that remain current after regeneration, using each phase's
   proper lifecycle (dry-run-only materiality/core checks, controlled scenario
   grounding, and explicit commit paths for semantic translation changes).
4. Run an ordinary 285-item benchmark with no apply/refinement flag.
5. Compare aggregate and per-item transitions with the stable pre-Step-24 state.
6. Only then decide whether descriptive/status predicates deserve a principled
   fragment extension; do not add them solely to recover `dev-255`.
