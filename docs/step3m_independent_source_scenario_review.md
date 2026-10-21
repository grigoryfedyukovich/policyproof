# Step 3M — Independent source interpretation and scenario grounding

**Status:** implemented research-only annotation workflow, layered on Step 3L with its macOS Bash wrapper fix. Neither production policy verification nor gates nor CAR/scenario/question prompts are changed. No source-applicability or release certification is generated.

## Motivation

Step 3L correctly distinguishes typed membership from participant binding, but its six-report study ended with four **unannotated** goals. Repeating that audit cannot improve evidence. Step 3M creates two explicit, independently reviewed inputs and safely merges them into the established Step 3L checker:

1. **Source review:** enumerate entities, signatures, source-anchored Horn implications, and exact role goals. Do **not** assert scenario facts. Source anchors come only from recorded Step 3J definition fragments or bound core rules, and exact source quotes must match. The reviewer may leave goals null when interpretation is uncertain.
2. **Scenario review:** with the typed vocabulary frozen, provide only exact scenario-quoted positive or explicitly negative facts. Lack of a contract is not proof of no contract; signing up with an agency is not automatically a contractual employment relationship. The scenario file is linked to the SHA-256 digest of the completed source review.
3. **Assemble:** verify both inputs and their evidence hashes; reject unknown fields, missing source quote anchors, stale source models, incorrect entity sorts, fabricated scenario quotes and inconsistent semantic annotations between classical and normal-case on identical source/scenario; then run the existing Step 3L checker. Missing prerequisites are reported, never filled in.

All tasks are **separate research reviews**, not a new LLM repair/refinement phase in the production pipeline. The prompts contain no benchmark gold labels. Text-quote validation is not semantic fidelity validation. Human or independent-model review is necessary to justify a clause interpretation.

## Commands from the repository root

```bash
export PYTHON="$(pwd)/.venv/bin/python"
export EVIDENCE="$HOME/Downloads/step3j-results.zip"
export WORK="$(pwd)/b0plus-step3m-annotations"
export RESULTS="$(pwd)/b0plus-step3m-reviewed-results"

bash scripts/validate_step3m_local.sh --full

# Stage A: generate source definition tasks and editable source.json files.
bash scripts/run_step3m_annotations.sh emit-source "$EVIDENCE" "$WORK"

# Independently complete each packs/<item>__<mode>/source.json by reading source.prompt.txt.
# Then stage B validates the reviewed source rules and emits scenario-only tasks.
bash scripts/run_step3m_annotations.sh emit-scenario "$EVIDENCE" "$WORK"

# Independently complete each packs/<item>__<mode>/scenario.json using scenario.prompt.txt.
# Then assemble, validate, and run the existing Step 3L typed checker.
bash scripts/run_step3m_annotations.sh assemble "$EVIDENCE" "$WORK" "$RESULTS"

cat "$RESULTS/annotation_frontier.csv"
cat "$RESULTS/step3l_checked/role_scope_summary.md"
```

The generator refuses to overwrite completed review inputs. If you need to restart a stage, use a new work directory. It is safe to leave reviews unannotated to establish an initial dry-run baseline. The research questions concern **whether the source says a role applies** and **whether the scenario supplies the needed facts**, not whether a Boolean proof succeeded in an incomplete abstraction.

## Reviewing the agency-worker example

The source definition provides two potentially sufficient clauses: temporary work under contract, and seeking work through entertainment/modelling agencies. An exclusion applies to permanent/fixed-term placements. The existing scenario says the daughter signed up with a modelling agency and completed jobs; it does **not explicitly** say she signed an employment contract. Treat contractual status and any ambiguous category prerequisite as unknown unless exact independent evidence establishes them. Source-defined domain membership and the actual agency–daughter payment relation are separate obligations. A declared rule must be tied to the exact source fragment or core clause, and the complete inference path checked by Step 3L.

The tool deliberately does not pre-fill legal implications or scenario literals: otherwise it would silently turn assumptions into evidence. Using the same model to interpret the source and to supply supposed scenario facts is not a substitute for independently evaluating both mappings. Even an annotation-level positive cannot release an answer while other source-scope obligations remain.

## Outputs and gates

- `packs/<item>__<mode>/source.prompt.txt`, `source.json`
- `packs/<item>__<mode>/scenario.prompt.txt`, `scenario.json`
- `annotation_summary.json`, `annotation_frontier.csv`
- `merged_reviews/` — validated Step 3L-compatible native reviews
- `step3l_checked/` — full typed forward-chaining audit

The provided Step 3J archive has six mode-specific rows. Only two rows (one per mode of the agency-payment case) contain typed goals; the remaining rows are kept to preserve complete coverage and independent hash binding. The other 26 source obligations remain separate, unresolved, and **out of scope**.

**Acceptance:** synthetic tests demonstrate correct binding, wrong quotes, unknown prerequisites, unreviewed absence, stale hashes and cross-mode divergence. A dry run on the supplied six Step 3J reports must yield four unannotated goals and zero releases. No full 285-item evaluation yet.
