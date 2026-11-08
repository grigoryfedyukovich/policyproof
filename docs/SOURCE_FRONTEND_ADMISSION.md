# Source admission frontend

This document describes the prospective source-admission frontend added after the
8-case transfer run stopped at source admission. It does not relabel that run,
repair its stored responses, or claim a new model result. The preserved run
remains a failed source-admission experiment.

## Goal

The frontend makes source completeness and request binding executable before an
initial candidate is dispatched. In particular, it prevents a fixed operator
vocabulary, a source-authored replacement query, or a decision-dependent source
guard from silently becoming part of candidate generation.

## Pipeline

1. **Seal the target/output binding.** The operator supplies a target description
   and one output symbol. The query must be exactly a reference to that output
   symbol; an equation, negation or tautology over the same output is rejected.
2. **Build a source-discovery request.** Policy text, its exact hash, the target,
   the exact citation catalog, and the exact `SourceInventoryDraft` JSON schema
   are bound into one request. The source author cannot supply a candidate query.
3. **Parse a cited source inventory.** Predicates are typed as `fact` or
   `derived`. Every prerequisite, alternative, exception, definition, and
   constraint binds executable predicate references and source quote IDs.
   Unconditional applicability has an explicit variant; conditional applicability
   may reference factual predicates only. Native solver-free type checking also
   requires Boolean assertions/guards, validates nested operand sorts and rejects
   undeclared enum/group references.
4. **Build an independent review request in code.** The reviewer receives the
   exact source request and inventory plus the exact review response schema.
   Admission requires review coverage of every predicate and requirement.
   Findings or explicit source gaps fail closed.
5. **Derive and freeze the generation vocabulary.** Only predicates from the
   admitted reviewed inventory enter the neutral vocabulary. Unknown factual
   values remain unknown; absence from observations never means false.
6. **Compile generation structure in code.** The decision/output declaration and
   fixed query are added by the host. The initial request receives public policy,
   question, and scenario text, sanitized declaration meanings, the fixed query,
   and the native `FormulaReply` schema. It does not receive source quote handles,
   requirement IDs, review outcomes, or a source-authored solution program.
7. **Run byte-bound preflight before dispatch.** Source request, inventory,
   reviewer request, review, initial request, and registration bytes are parsed
   and hashed again. The neutral skeleton is parsed through PolicyProof's native
   `FormulaReply` model. Only a successful preflight may invoke the initial
   provider.

`bench/source_frontend_pilot.py` provides a provider-neutral controller for this
sequence. It accounts source-contract, independent-reference, initial, and repair
calls separately. It contains no repair fallback: a failed source parent stops
before candidate generation.

## Failure-to-enforcement map

| Preserved failure | New enforcement |
| --- | --- |
| Operator skeleton contained `kind: symbol` and omitted required `description` | The actual native `FormulaReply` parser runs before dispatch; the malformed skeleton is rejected locally. |
| Denver vocabulary omitted the primary-account restriction and educator exception | Vocabulary is derived only after cited source inventory plus independent exact-coverage review; missing requirements are explicit gaps/findings and block admission. |
| SFMOMA source reply replaced the frozen question with `answer = program_condition` | Source inventory has no `query` field and forbids extra fields; the query is compiled solely from the sealed target/output binding. |
| SFMOMA applicability guards referenced the decision variable | Source predicates cannot have decision role; conditional guards may reference `fact` predicates only; unconditional applicability compiles to literal `true`. |
| A validated object could later differ from dispatched bytes | Every stage has a semantic self-hash, and dispatch preflight verifies the exact trusted request/registration byte hashes. |

## Trust boundary

These checks establish representation, lineage, and source-contract discipline.
They do not prove that a model found every policy requirement or that an
independent reviewer is semantically correct. A complete source inventory remains
an auditable source-side hypothesis. The purpose of admission is to expose and
stop incomplete or malformed hypotheses before candidate generation, not to turn
source interpretation into a theorem.

The controller freezes each request before invoking its callback, rejects request
mutation, and preserves attempted-call accounting when a provider or local
preflight fails. `INITIAL_DISPATCH_FAILED` means an initial call was attempted;
it is distinct from a source failure with zero initial calls. There is no retry.
An initial response is returned as provider data, not an admitted executable
candidate or released answer; downstream native assessment remains necessary.

The prospective lightweight formula schema is checked for parity with the
historical solver-first schema. The historical entrypoint remains byte-pinned;
extracting new shared models must not remove its public exports or alter its
registered source bytes.
