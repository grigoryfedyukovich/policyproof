# Repair authoring v3.5

The additive `commitment-repair-034-v35` development profile makes saved initial
evidence available to the repair author in its original authoring schema. It
adds `bench/commitment_repair_v35.py` to the
[v3.4 profile](COMMITMENT_REPAIR_V34.md) and uses its existing semantic validator.

## Saved initial evidence

A repair job requires `--initial-job` pointing to a completed v3.5 initial job.
Preparation verifies the saved request, registration, first response, collection
artifacts and result, then replays the assessment against the exact public input,
target and parent. Altered artifacts or another parent are rejected before a
repair request is written. This first interface supports saved initial jobs;
arbitrary historical parents and chained repair jobs need separate handling.

The request exposes the original authored rules, cited observations, reported
claims, multipart query bindings and typed uncertainties, together with the
repair agenda. Authored citations use `source/quote`; native solver citations
retain their internal offsets. The model can copy unchanged authored content
and submit complete rules and observations for validation. This carries the
original source interpretation forward as a reviewable hypothesis.

An OPEN assessment supplies context for another assessment. Its contents do not
authorize a binary fallback, omitted rules, inherited fact references or exact
`retain`. Every proposed child still passes the existing evidence, delta,
target, consistency, uncertainty and release checks. Solver witnesses remain
possible assignments rather than observed facts.

## Edits and release authority

Use `action="edit"` with explicit add/replace/remove operations for rules and
observations, declaration operations, and per-part query replacements. The
`entry_id` supplied for an observation identifies the original entry to edit;
it conveys no fact-validation authority. Omitted edit categories preserve the
original authored content, including uncertainty. Changing uncertainty requires
an owned, cited `uncertainty_reason`. Clearing or revising inherited uncertainty
also requires explicit `correct` or `withdraw` intent with a matching cited
semantic defect. This guard applies to both complete `patch` replies and
materialized `edit` replies; changing reply form cannot bypass it.

Each edit carries its reason and source evidence. Operator code constructs a
complete patch and derives mechanical delta receipts from actual changes. A
correction still needs an explicit semantic defect and owned evidence.
Withdrawing an observation still needs a supported reason. The operator does
not invent the semantic intent or evidence needed to accept a response. The
complete strict v3.4 `action="patch"` form is also available.

For example, an unchanged OPEN hypothesis can be reassessed with this reply:

```json
{
  "action": "edit",
  "intent": "retain",
  "defect_kind": "none",
  "reason": "Reassess the complete unchanged initial hypothesis."
}
```

This rebuilds and checks the candidate. It differs from `action="retain"`, which
requires an existing binary release certificate.

Requests include `quote_options`: schema-shaped `source/quote` records with
enough exact context to identify repeated source passages. Copy those two fields
without changing their text. Ambiguous quotations continue to fail validation.

A v3.5 release certificate wraps the unchanged v3.4 engine certificate and binds
the v3.5 operator identity. Exact retention requires that certificate for the
same input, target and candidate. Certified-parent protection and suspension
after a cited semantic objection remain enforced. Certificates record validation
checks; they do not establish that an English interpretation is true. If a
corrective reply reproduces the exact certificate it also revoked, publication
is suspended and no successor certificate is issued.

## Native lifecycle

Materialize a new runtime before preparing either job, and use that runtime for
collection. The following commands assume public input, a sealed target and a
completed initial job already exist:

```bash
.venv/bin/python -B bench/policyproof_profiles.py materialize \
  commitment-repair-034-v35 --runtime /absolute/new/runtime

.venv/bin/python -B /absolute/new/runtime/bench/commitment_repair_v35.py prepare \
  --public /absolute/public.json --parent /absolute/parent.json \
  --target /absolute/target.json --initial-job /absolute/initial-job \
  --certificate /absolute/initial-job/certificate.json \
  --out /absolute/new/repair-job --requested-model MODEL --development

.venv/bin/python -B /absolute/new/runtime/bench/commitment_repair_v35.py collect \
  --out /absolute/new/repair-job
```

For initial generation, use `prepare --initial` with public input and target,
then save the first authored response as `response.json` before collection.
For an OPEN parent, omit `--certificate`. Save the exact initial candidate as
the repair's parent file. Each job allows one first response and a new output
directory. The lifecycle prepares and collects files; it does not dispatch a
model.

`tools/build_repair_v35_profile.py --check` verifies the deterministic code-only
overlay. Existing source profiles and completed experiments retain their
original bytes and meaning. Offline contract validation supports implementation
readiness; real-policy coverage and precision require a separately registered
comparison containing source-adjudicated initial misses and equal call budgets.
