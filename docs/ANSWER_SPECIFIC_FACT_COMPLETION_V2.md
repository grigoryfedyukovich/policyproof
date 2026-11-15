# Quoted evidence and a frozen assessment basis (V2)

`bench.answer_specific_fact_completion_v2` is an opt-in successor to the V1
clarification workflow. It addresses evidence that was recorded locally but absent
from model-visible inputs. V1 public APIs, formats and request/reply contracts
remain available; old captures are not upgraded or re-scored.

V2 preserves the original native-valid A. A compatible fact creates a new public
snapshot and follows the same six fresh stages: target, interpretation, temporal
anchor, source inventory, generation, V3.5.3 review. Binary release still requires
native-valid retain. Missing, malformed, rejected and failed stages count; no
retry, repair, cross-lane fallback or provider dispatch is added.

## Evidence presented to every stage

Common V1 plan, evidence, context and first-response records are reused as data
contracts. `prepare_draft` adds a V2 basis record and optional typed record parse.
For a source document, the new scenario and each request expose:

- document identity/URL and exact document SHA-256;
- observation/recording times and declared origin;
- exact quoted strings and decoded-character spans in the document;
- typed field observations when a supported record parser is used;
- explicit limits: byte/quote integrity does not establish issuer authenticity,
  semantic truth, legal authorization or clearance of other rights.

Document mode does **not** render the query's `true_statement`/`false_statement` as
an overall answer. Models receive actual quoted fields and derive the answer from
the policy. User reports retain their declared statement and origin, without
inheriting document bytes, parser observations or authenticated provenance.

All rendered content belongs to the new public/request hashes and local citation
catalogue. Any changed bytes, quote, identity, basis or prepared request fails replay.
Quoted text is data, never an instruction to the operator or model.

## Assessment basis

`prepare_basis(bundle, proposal, plan, specification)` requires a reviewed
`BasisReview` bound to the exact original public hash and the hash of its literal
target meaning (`base._meaning(plan["literal_target"])`). It includes question
citations, reviewer/record identity, reason and timezone-aware timestamp, plus:

- `basis`: `supplied_snapshot` or `external_verification`;
- `status`: `supported` or `unresolved`;
- optional `record_target`: institution namespace and exact object ID.
- optional `schema_presentation_profile`: `json-schema-2020-12-v1` for new sessions
  using the formally checked schema presentation described below. Omit it for
  historical V2 presentation; it is not added to existing basis records.

The basis must be reviewed before evidence collection/dispatch in a session and
stays immutable. Its scope preservation is an explicit reviewed attestation,
**not** machine proof that an arbitrary question is conditional. A real external
verification question cannot be changed to snapshot reasoning to obtain an answer.
An unresolved basis yields `assessment_basis_review_required`. V2 does not
implement external issuer authentication: `external_verification` yields
`external_verification_required`, A, and zero model calls, even with a parsed
document and valid hash. A separate registered verification operation is required.

For `supplied_snapshot`, prompts require truth and uncertainty materiality to use
that same basis. Authentication uncertainty is not automatically invariant:
missing fields, wrong identities, conflicting evidence, source gaps and genuinely
required external verification may remain material. No uncertainty-kind string or
YES/NO polarity grants an exemption. Native substantive-unknown gates are unchanged.

## Narrow offline record parsers

`bench.answer_specific_document_records.parse_record(specification, raw_bytes)`
supports these **observations**, without returning eligibility, permission or YES/NO:

| Namespace | Identity | Status field | Image field |
| --- | --- | --- | --- |
| `cma` | `data.id` (or one-element `data` array) | `share_license_status`: `CC0`, `Copyrighted`, `Other` | not inferred from metadata licence |
| `aic` | `data.id` | `is_public_domain`: JSON Boolean | `image_id`: string or null |
| `met` | `objectID` | `isPublicDomain`: JSON Boolean | `primaryImage`: string or null |

`RecordSpecification` includes institution, strict positive integer object ID,
exact HTTPS endpoint URL and expected byte SHA-256. Only known endpoint hosts,
paths and narrowly permitted query parameters are accepted. A syntactically valid
official URL is not proof of an authenticated fetch; no network request occurs.
String `"true"`, numeric `1`, unknown enum values, missing fields, duplicate JSON
keys, nonfinite numbers, foreign IDs and unsupported endpoints remain unresolved.
Nested decoy IDs and text containing a fake field are not selected. Quote spans
locate the actual object members, including JSON escaping and whitespace.

Metadata marked CC0 cannot substitute for an image-status field. Parser output
contains raw values and quotes, never a derived CC0 eligibility verdict. A matched
record selector is mandatory for recognized institutional documents. Missing or
mismatched selectors/parses block intake; a user report cannot acquire parser
provenance. Generic documents still require the existing explicit reviewed
uncertainty/source link; V2 does not infer semantic correspondence by text matching.

## Defined V2 response envelope

Every model-visible request uses a V2 protocol and this schema-root envelope:

```json
{
  "assessment_basis": "supplied_snapshot",
  "response": {"<native component fields>": "<native component values>"}
}
```

The native schema, including its definitions, is embedded in `response`.
The acknowledgment must match the frozen basis at every stage; extra outer fields,
duplicate keys and bare native replies fail. The request and outcome contain the
basis-record hash, and capture binds the exact request. The model does not retype
a digest. Acknowledgment is not proof that a model's reasoning is correct.

Literal first envelope bytes are preserved unchanged using the common exclusive
capture record. The contained response object is encoded deterministically and
passed unchanged to the existing native validator. This is the newly defined V2
contract, not an adapter that repairs a legacy response. Outcomes distinguish
model-visible request/raw hashes, native validation-request hash and the derived
native-response hash. The same unwrapped native request is used for review
validation and retain-or-abstain resolution. No unknown, kind, disposition or
polarity is rewritten.

## Opt-in JSON Schema presentation

For a **new** session, include this field in the reviewed basis specification:

```json
{"schema_presentation_profile": "json-schema-2020-12-v1"}
```

This is one field of the full basis specification, not a complete specification.
The profile is bound into the basis/session records and new request hashes. Model
request protocols become
`answer-specific-fact-completion-v2/json-schema-2020-12-v1/STAGE`.
The profile does not change response envelopes, native semantic validators,
uncertainty materiality, or the requirement for independent binary review.

The presentation removes only empty `allOf` arrays at JSON Schema locations,
declares the 2020-12 dialect, and checks the resulting complete schema. It does
not traverse literal values in `const`, `default` or `examples`, delete nonempty
constraints, repair replies, or reinterpret an old capture as a new request.
Malformed `anyOf`/`oneOf` still fail. Empty `enum` remains unmodified and is
explicitly rejected by this dispatch profile as unsatisfiable, although the
2020-12 metaschema permits it. Other dialects are unsupported by this profile.

Formal checking requires the project's already-declared `jsonschema` development
dependency. If unavailable, the new profile fails before preparing a send; it
does not install dependencies or skip validation. Legacy presentation/capture
remains usable without that dependency. Historical V2 request bytes and hashes,
including any previously recorded schema defect, remain unchanged.

Before freezing and sending **each** newly prepared stage, use the
[dispatch preflight boundary](ANSWER_SPECIFIC_EXPERIMENT_IO.md#schema-and-dispatch-preflight).
This includes the dynamically created review stage. Keep failed preflights in
the registered denominator as operational failures with zero sent model calls.

## CLI and library

Run from the repository with its existing dependencies:

```sh
PYTHONPATH=backend .venv/bin/python -B -m bench.answer_specific_fact_completion_v2 \
  start --session evidence/my-v2-continuation \
  --bundle original-bundle.json --proposal original-abstention.json \
  --spec reviewed-query.json --basis-spec reviewed-basis.json
```

The basis specification uses the fields above. Institutional record selectors are
reviewed against the original task, before the observed record can be used to
choose a convenient object. Export input schemas with
`BasisReview.model_json_schema()` and `RecordSpecification.model_json_schema()`.

```text
evidence --session SESSION --spec fact-evidence.json --document document.json \
         --record-spec institutional-record-spec.json
context  --session SESSION --spec context-review.json
draft    --session SESSION
next     --session SESSION
capture  --session SESSION --stage target --reply first-envelope.bin \
         --capture-id unique-job-id --at 2026-11-13T12:00:00-05:00
status   --session SESSION
export   --session SESSION --output new-outcome.json
```

`--record-spec` is omitted for generic documents/user reports. The `next` command
prepares a request only; `--missing` records a missing first reply. Use a fresh
registered session with one clarification and at most six stage attempts. All
artifact writes are exclusive, and the V2 session manifest binds the original V1
manifest plus the basis. Retain the whole directory for deterministic replay.

Library calls follow the same sequence: common `prepare_plan`, V2 `prepare_basis`,
common `record_evidence`/`record_context_review`, optional `parse_record`, V2
`prepare_draft`, then `evaluate_continuation` and common `capture_response`.

Offline controls qualify contracts and data flow, not improved model performance.
The registered public-record run's lost NO and all original scores remain intact.
A separately frozen matched live comparison is still required to measure whether
the clearer evidence presentation changes retention. Keep generated evidence and
reports under ignored `evidence/`; no Python permissions or dependencies need change.

## Opt-in CMA primary-image observations

`RecordSpecification.observation_profile="cma-primary-image-v1"` retains the
ordinary CMA object-ID/status observations and adds literal present
`accession_number`, `images.web.filename` and `images.web.url` fields. Nested
paths and decoded-character quote spans bind them to the same supplied record.
An image URL is structurally accepted only on the institutional HTTPS CDN route;
present non-null filename/accession values must agree with its path. Optional
null corroborators are quoted as unknown and do not become new prerequisites.
This is reported
association, not independent asset authentication or a licence conclusion.

Present null/malformed fields carry their literal values and `structural_status`
in observations. An absent field generates no observation or invented citation.
The top-level `primary_image` diagnostic distinguishes `missing`, `null`,
`invalid` and `observed`; it remains evaluator-only. V2 and source packets copy
the actual observations/citations, including their structural annotations. A
missing optional image does not erase a valid Copyrighted status observation.
If the original task specifies an exact image URL, callers can bind it with
`expected_primary_image_url`; missing, invalid or different source identity then
fails closed. This selector requires the new CMA profile.

The default profile omits both new optional specification keys, preserving legacy
records and hashes. Using richer observations changes public inputs and requires
fresh source qualification and a separately registered continuation. Neither a
CDN URL nor CC0 artwork status automatically grants third-party clearance or
upgrades a necessary policy relation into a sufficient one.
