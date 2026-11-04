# Parent-bound commitment repair v3.2

Profile `commitment-repair-034-v32` is an additive development successor to
v3.1. It addresses the declaration-rewriting and blanket-uncertainty failure
classes found in the completed 60-policy comparison. V1, v2, v3 and v3.1 code,
profiles, requests, replies and scores remain byte-for-byte historical inputs.
V3.2 does not establish an accuracy improvement and does not resume round 3.

## Parent-bound authoring

The prepared request contains the immutable parent, its digest, a declaration
inventory and a primitive-fact inventory. A reply omits unchanged declarations.
It uses an explicit `add`, `replace` or `remove` operation only for a real
declaration change, so punctuation or wording cannot drift through routine
re-authoring. Materialization starts from a deep copy of the registered parent.

Replace and remove operations acknowledge the exact symbol. The operator also
computes affected old rules and query meaning. Query acknowledgements require
question evidence; rule acknowledgements require policy evidence. Missing,
extra and duplicate acknowledgements are reported together and reject the
one-shot proposal. No prose normalization decides that two declarations mean
the same thing.

Top-level fact withdrawals use an operator-issued ID bound to both the parent
digest and normalized assertion. The inventory separately records the legacy
assertion hash. An ID from another parent, or a missing, duplicate or extra ID,
fails. The parent formula format does not bind citations to individual premise
atoms, so inherited provenance is explicitly `missing`; it is never inferred
from a formula-level evidence field. Factual branches remain assertion-based:
their main-child parent does not exist when the outward request is frozen, so
truthful branch-scoped IDs cannot yet be issued.

## Structured uncertainty and release

Uncertainty records name one of `primitive_fact`, `source_rule`, `source_scope`
or `target_meaning`, the affected components, a plain-language issue and exact
source quotes. Primitive-fact evidence is owned by question/scenario, source
rule and scope evidence by policy, and target-meaning evidence by the question.
Unresolved factual readings have stable IDs and must be bound by exactly one
uncertainty record. The historical branch ledger and withdrawal checks run
before v3.2 assesses their materiality.

Only primitive-fact uncertainty can be released, and only as
`irrelevant_within_encoding`. The affected symbols must be primitive facts and
must not remain asserted in the main premise. An omitted domain means the full
Boolean domain. Numeric or restricted domains must be explicit, source-cited
expressions over the affected facts; endpoint samples are never treated as a
proof.

For each admitted domain, the operator asks three bounded solver questions:

1. Is the encoded domain nonempty?
2. Does every affected-fact valuation have at least one consistent extension
   through the complete declarations, rules and premise?
3. Can any consistent extension have the opposite query polarity?

The second check is quantified over all other symbols. It catches correlated
Boolean cases and numeric interior consistency holes instead of silently
dropping inconsistent subdomains. A counterexample, open or changed branch,
unknown result, timeout, unsupported domain, empty domain or exhausted shared
budget withholds release. Receipts bind the public input, materialized formula,
complete normalized readings, domain, solver outcomes and registered budgets.
Source-rule, source-scope and target-meaning uncertainty remains blocking.

This proves only robustness of the supplied encoding. It cannot prove that the
encoding exhausts the English source, that a citation is semantically correct,
or that the policy itself is current or authoritative.

## Exact transport boundary

The response is one UTF-8 JSON object. Duplicate keys, including escaped forms
of the same key, arrays/scalars, a second object and arbitrary trailing text
fail. Normal JSON whitespace is accepted. One preregistered adapter may remove
exactly one final literal two-byte `\\n` trailer (bytes `0x5c 0x6e`) after an
otherwise complete object. Nothing may follow that trailer and no general
replacement or stripping occurs.

Collection preserves immutable raw, adapted and canonical-object artifacts and
hashes each form separately. The transport receipt identifies whether ordinary
JSON parsing or the literal-trailer adapter was used. Completed collection is
idempotent; changed source identity, request bytes, response bytes, intermediate
artifacts or seals fail before semantic reuse. Historical versions retain their
original transport behavior.

## Native lifecycle

Use the existing environment; do not install, repair or change permissions on
Python. A frozen cohort is required outside explicitly recorded development
work.

```bash
python -B bench/policyproof_profiles.py materialize commitment-repair-034-v32 \
  --runtime /absolute/new/v32-runtime
python -B /absolute/new/v32-runtime/bench/commitment_repair_v32.py prepare \
  --public /absolute/public.json --parent /absolute/parent.json \
  --cohort /absolute/frozen-cohort --out /absolute/new/repair-job \
  --requested-model REQUESTED_IDENTIFIER
python -B /absolute/new/v32-runtime/bench/commitment_repair_v32.py collect \
  --out /absolute/new/repair-job
```

`--timeout-ms` controls inherited formula checks. The separately registered
`--robustness-check-budget` and `--robustness-timeout-ms` bound the entire
uncertainty phase, not an unlimited sequence of per-record retries. Preparation
defaults the total robustness timeout to the formula timeout. There is one
response attempt and no validator-feedback retry.

Passing the committed synthetic, preservation and profile tests establishes
implementation readiness only. A live matched comparison, independent source
adjudication and sample-size/cost registration remain a separately authorized
experiment.
