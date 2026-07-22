# PolicyProof external-validation specification 0.8.0

This document extends the 0.7 pilot-release specification. It defines the benchmark-governance and repeated-provider certification contracts required before PolicyProof can make claims about live translation reliability or real-domain soundness.

## 1. Benchmark package

A benchmark package MUST be content-addressed and MUST bind each case to:

- a stable case identifier;
- a source-corpus case identifier;
- a policy semantic hash;
- a normalized query SHA-256;
- a development, validation, or test split;
- source-origin and license metadata;
- an expected redundant-translation alignment status;
- the number of gold claims.

The package manifest MUST bind the SHA-256 of the source corpus manifest and every benchmark data file. Any changed byte MUST invalidate the package.

## 2. Annotation and adjudication

A release benchmark requires at least two annotations by distinct annotators per case. An accepted annotation records:

- expected alignment status;
- expected solver findings;
- confidence;
- rationale and optional evidence notes;
- annotator identity and timestamp;
- whether the record is a generated fixture.

Matching labels from the required number of distinct annotators form consensus. Disagreement remains unresolved until a separate adjudicator records a final disposition and references the annotations considered. Cases may be accepted, excluded, or marked as requiring adjudication.

Fixture annotations MUST remain distinguishable from independent human judgments. A package containing only fixture labels MUST NOT claim independent adjudication.

## 3. Split governance and leakage

Development, validation, and test splits are immutable once a package is sealed. Exact duplicate normalized query texts MUST be assigned to one split as a group. Validation MUST report:

- exact cross-split duplicates;
- near-duplicate cross-split pairs above a configured shingle-Jaccard threshold;
- unresolved and excluded cases;
- fixture-only resolved cases.

Exact cross-split duplicates fail the package. Near duplicates are surfaced for human review and may become a release blocker under a stricter domain-specific policy.

## 4. Hidden-test handling

Live-model prompt development MUST use only development data. Threshold selection MAY use validation data. Final certification MUST run on the sealed test split. Deployment tooling SHOULD support a public package with test labels withheld and a separate protected label package.

## 5. Repeated provider certification

A certification run executes three independent translator calls per case and repeats the ensemble at least three times unless a stricter plan is configured. Every call records:

- provider and returned model;
- response and request identifiers when available;
- prompt and schema versions;
- translator identifier;
- latency and numeric usage fields;
- raw structured output when retention policy permits;
- policy-hash and translator-ID binding status;
- canonical semantic fingerprint and gold-semantic match.

Every repetition runs the standard intake, semantic-alignment, and solver-verification pipeline. The run reports parse, semantic-match, alignment-match, exact-finding, and stable-case rates, plus false-positive `VALID` decisions and latency percentiles.

## 6. Certification artifact

The complete certification run is serialized as an immutable artifact with a canonical SHA-256 over all fields except the hash itself. The artifact MUST verify before publication or comparison.

The default gate requires:

- parse rate = 1.0;
- semantic-match rate >= 0.99;
- alignment-match rate >= 0.99;
- exact-finding match rate >= 0.99;
- stable-case rate >= 0.99;
- zero false-positive `VALID` results.

A model, prompt, schema, policy, provider, or benchmark-package change invalidates the previous certification.

## 7. Local fixture package

`evals/adjudicated/v0.1` contains 1,200 case references and 2,400 deterministic fixture annotations derived from the synthetic corpus. It exists to test governance, integrity, leakage, and certification mechanics. It is not independently human-adjudicated and does not establish external validity.

## 8. Required operational claims

A passing local replay establishes only deterministic regression of the implementation. Claims about a live LLM require actual network-provider calls. Claims about real-domain soundness require independently adjudicated, held-out, naturally occurring cases and confidence intervals over repeated live runs.
