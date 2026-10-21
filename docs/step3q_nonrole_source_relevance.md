# Step 3Q — Evidence-bound, independent review of non-role source obligations

## Motivation and precise scope

Step 3P tested 20 bounded hypotheses for signed exclusions and membership-guard
interpretations. None changed a typed role goal. `dev-245` still lacks
scenario facts for agency/worker/hirer relationships. That result **does not**
resolve 26 different, source-level obligations outside the typed-domain review:
core-rule qualification/completeness and the materiality of overlapping source
fragments.

Step 3Q provides a *read-only research workflow* for these 26 obligations.
It reads the six Step 3J source-obligation records and six Step 3P sensitivity
records, requires their evidence digests to agree, and emits a question/source/
scenario/core-bound review document for each item and mode. Neither original
CAR nor scenario/question JSON is modified. The tool does **not** use benchmark
labels or call an LLM.

## Two non-role obligation categories

1. `unsupported_fragment_relevance`: determine whether a particular original
   source fragment could qualify, restrict, contradict, override or otherwise
   affect this specific proof result. A reviewer can mark `unknown`,
   `potentially_material`, or `irrelevant_with_explanation`.
2. `core_source_scope_completeness`: review the corresponding source core
   passage for omitted qualifiers. A reviewer can mark `unknown`,
   `possible_missing_qualifier`, or `no_missing_qualifier_identified`.

These are **reviewer interpretations**, not discharged solver proof obligations.
Even `irrelevant_with_explanation` or `no_missing_qualifier_identified` cannot
certify source-wide completeness, or clear `policy_overlap` in production.

## Evidence requirements

- The Step 3J and Step 3P reports must have valid canonical hashes and match
  by exact `(item, mode)` and Step 3J evidence hash.
- All six replay dossiers must be present and anchored to Step 3J source hashes.
- A reviewer must retain the entire immutable template header, replay-bound
  core context, obligation IDs, source-anchor digests and entry ordering.
- Each answered obligation needs a **verbatim source excerpt** from its own
  clause, a **verbatim core excerpt** from one replay-bound core rule, and an
  explanatory rationale. Potentially material or incomplete cases require a
  proposed repair or a concrete question to be resolved.
- The same anchored source judgment cannot contradict itself across classical
  and normal-case diagnostic modes (same item, source, core and passage).
- Unknown remains a first-class answer. There is no 'no known defeater implies
  no defeater' or obligation-to-permission rule.

Verbatim evidence is necessary for auditability, but does not prove that the
reviewer's reasoning is true. In particular, a reviewed status **cannot**
certify exhaustive coverage of unextracted governing source spans.

## Reproduce using the existing local frozen evidence

```bash
export PYTHON="$(pwd)/.venv/bin/python"
bash scripts/validate_step3q_local.sh --full
bash scripts/run_step3q_fragment_review.sh \
  ~/Downloads/step3j-results.zip \
  ~/Downloads/step3p-semantic-sensitivity.zip \
  "$(pwd)/b0plus-step3q-unreviewed"
cat b0plus-step3q-unreviewed/fragment_review_summary.md
```

Complete each `review_templates/*.json` separately with the accompanying
`*.prompt.txt`. Put **only** the completed `*.json` files in a new `reviews/`
directory, retaining their exact names and header fields. Then run into a
new, empty destination:

```bash
bash scripts/run_step3q_fragment_review.sh \
  ~/Downloads/step3j-results.zip \
  ~/Downloads/step3p-semantic-sensitivity.zip \
  "$(pwd)/b0plus-step3q-checked" \
  "$(pwd)/reviews"
```

Outputs are `fragment_review_results.json`, `fragment_review_frontier.csv`,
`fragment_review_summary.md`, and source-bound review prompts (when emitting
unreviewed templates). The runner fails closed on missing, additional or
changed review entries, stale hashes, fabricated quote substrings, contradictory
mode judgments, malformed dispositions, and overwrite attempts. The
`review_status=analyst_reviewed` option requires **every** non-role obligation
to be reviewed; use `unknown` if evidence is insufficient.

### Six-report baseline (unfilled review)

| Item | Per-mode non-role obligations | Both modes |
|---|---:|---:|
| `dev-107` | 5 | 10 |
| `dev-136` | 6 | 12 |
| `dev-245` | 2 | 4 |
| **Total** | | **26** |

These 26 are separate from the four unresolved typed-role goals in `dev-245`
(two in each mode). The 20 source fragments reported in Step 3I are included
among the audit evidence; only the non-role Step 3J obligations are counted
here, so fragments are not double-counted as automatically certified facts.

## Security, science and release boundary

- No import path from production policy verification; the experiment is in
  `bench/` and `scripts/` only.
- No release, source applicability or source completeness certification,
  even when every review entry is filled.
- No mutations to Step 3J/3P inputs, frozen CAR/scenario/question, source
  policies or existing verifier gates.
- An external, independent completeness argument and soundness-gated
  integration design remain necessary before any answer release.
- The full 285-item evaluation remains on hold.
