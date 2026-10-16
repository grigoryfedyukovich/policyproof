# Step 3F — Deontic-negative proof-local witness inventory

## Objective and disposition

The Step 3E triage separated conclusive but abstained results from vacuous
`INVALID` findings on unmatched question targets. It did not establish whether
an abstained outcome has a relevant, fully justified policy proof.

Step 3F addresses a precise diagnostic bug: the existing
`_rule_local_overlap_audit` only inventoried rules whose `source_outcome` shared
an *identical* symbol with the queried conclusion. In deontic closure, a source
prohibition `must_not_A` is a candidate support for `not(may_A)` even when the
question names `may_A`. Without the counterpart, an exact prohibition could be
invisible in proof-local evidence. **Finding a counterpart is not finding a
complete proof core or a source-fidelity certificate.**

The revised audit inventories, without changing semantics:

1. Source rules with a directly matching queried outcome.
2. For a `may_A` query, `must_not_A` source outcomes of the *same canonical
   action identity*, labeled `potential_negative_modal_witness`.
3. Verbatim source quote checks and source offsets into the original document.
4. Source atom index, source relation, guards, antecedents and exceptions.
5. Lexically overlapping unsupported policy fragments, with their retention
   reasons and original source offsets. Neither quote locality nor an apparently
   unrelated fragment is considered proof of irrelevance.

The separate `bench/b0plus_step3f_rule_witness.py` reads a completed frozen
experiment, validates every file hash, recomposes the frozen CAR once per
selected item/mode, and emits a *read-only* research report. It does not access
or modify benchmark gold values for selection; the solver finding comes from
existing replay summaries. Recomposition is not proof-core replay, so its
witness inventory is expressly labeled **potential**, not certified.

## Source-based observations from the earlier 14-item frozen Step 3C package

These observations come from the frozen Step 3C inputs and replay logs shipped
for review. They are not a new Step 3D replay or source-fidelity judgment.

| Item | Recorded finding | Source-verified rule witnesses | Unresolved lexical overlaps | Disposition |
| --- | --- | --- | --- | --- |
| `dev-107` | `INVALID` | One direct `must_not` sibling: no payment by personal credit card | Four candidate fragments, including payment timing/penalties | Source review required, abstention retained |
| `dev-136` | `VALID` | Two direct conditional filing rules | Five fragments, including possibly applicable first-year filing terms | Source review required, abstention retained |
| `dev-245` | `INVALID` | One direct `must_not` sibling: agency cannot refuse payment for hirer dissatisfaction | One definitional agency-worker fragment | Source/actor applicability review required, abstention retained |

The first result is a strong **candidate** for source-backed negative release,
but the witness does not prove that every exception was modeled. The filing case
must not be released solely because two quoted rules are present: applicability
of the dormant/trading-period conditions remains load-bearing. The agency case
must distinguish a definition of an agency worker from coverage of the question's
actor. Run the report on the Step 3D frozen replay to observe its updated actor
matching; the pre-Step-3D logs are not interchangeable.

## Exact local workflow

From the Step 3F repository:

```bash
export PYTHON="$(pwd)/.venv/bin/python"
bash scripts/validate_step3f_local.sh

export EXP="$(pwd)/b0plus-step3d-frozen-replay"
bash scripts/run_step3f_frozen_audit.sh "$EXP" \
  --item dev-107 --item dev-136 --item dev-245
```

Results are written under `$EXP/analysis/step3f/`:

- `rule_witnesses.json` — full machine-readable original-source witnesses;
- `rule_witnesses.md` — quoted and conditional evidence for source review;
- `review_frontier.csv` — review table. **All decisions start unreviewed.**

A full Step 3F audit of all 14 items uses no `--item` arguments. To rerun the
entire test suite locally, run `bash scripts/validate_step3f_local.sh --full`.
No LLM or JSON refilling is required for this step.

## Next research gate

Inspect the source-grounded witness and every unresolved fragment for the three
priority cases. A future source-reviewed release criterion would need an
independent, exhaustive argument that no relevant omitted qualifier or exception
can defeat the specific conclusion, not a shared noun, proof-quote proximity,
or agreement with a gold label. Until that is available the production
`policy_overlap` gate stays unchanged. Do not launch the full 285-item run on
this diagnostic-only improvement.
