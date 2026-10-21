# Step 3S — Frozen conditional-branch challenge (diagnostic only)

Step 3R is reproducible with a single command. This optional diagnostic is likewise
**self-contained**: the fixed Step 3R archive already bundles the Step 3J dossiers,
and this extension bundles the original, SHA-256 pinned `dev-136` CAR, prompt,
scenario and question (copied byte-for-byte from the frozen diagnostic snapshot).

From a clean extraction of this repository:

```bash
bash scripts/run_step3s_branch_challenge.sh
cat b0plus-step3s-branch-challenge/branch_challenge.md
```

No Downloads inputs, manual review-pack extraction, LLM, solver installation,
network, original 285 corpus or current-directory assumption are needed. For
an alternative output folder pass `--output PATH`. The output is idempotent
and refuses to overwrite changed results. It validates upstream Step 3R
archive hashes, the frozen four-file manifest, Step 3J hashes, both bound
core traces, source quotation, and its exact two-symbol antecedent.

This deliberately challenges **only the replay-bound rule `r-007`**, rather
than interpreting `r-006` or whole-policy legal outcomes by guesswork. Five
synthetic premise variants show how dropping a registration or dormancy fact
changes Boolean entailment of the *encoded antecedent*. A hypothetical
no-dormancy variant still triggers `r-007`, because the recorded rule lacks
that separate atom. This is a **possible missing qualifier**, not proof of an
error: a source-grounded invariant might imply dormancy from other facts.
A variant with conflicting trading aliases can similarly be a semantically
impossible hypothetical without additional invariants.

Never infer that a non-entailed antecedent proves that **one** return is due;
it only shows that the selected rule's activation is not derivable. These
checks do not certify source applicability, source completeness, or relevance
of the six outstanding `dev-136` fragments. No review decisions, committed
answers, production gates or frozen artifacts are changed.

Validation:

```bash
python3 -m pytest -q tests/test_step3s_branch_challenge.py
bash scripts/validate_step3r_local.sh
```

A source-fidelity repair requires an independently justified rule about dormant
periods / registration timing. The experiment does not silently manufacture it.
