# Candidate care-condition boundary for the next balanced pilot

This note records a **candidate source boundary**, not an executed experiment or
current-law determination. The prior care-condition continuation remains frozen
and unchanged.

## Why this source is clearer

The official legislation page for **The Social Security (Invalid Care Allowance)
Regulations 1976, regulation 4** exposes a structurally cleaner condition/exception
boundary than the earlier simplified care-hours snapshot:

- regulation 4(1) states the ordinary weekly caring condition in terms of at least
  35 hours;
- regulation 4(2) separately allows a week that fails 4(1) to be treated as
  satisfying it when the claimant establishes a temporary cessation plus the
  additional historical/treatment conditions in that paragraph.

For a source-reference experiment, this matters because an explicitly permanent
below-threshold arrangement can fail the temporary-cessation guard rather than
being forced through a broad definition of “stop”. Conversely, a genuinely
qualifying temporary below-threshold week can use the exception. The source also
supports a branch-aware approximate-hours case: the below-35 and at-least-35
branches can use different routes without making policy meaning uncertain.

Source metadata recorded on 2026-11-06:

- authority: legislation.gov.uk;
- instrument: The Social Security (Invalid Care Allowance) Regulations 1976,
  S.I. 1976/409;
- provision: regulation 4;
- candidate version for the historical control: **Original (As made)**;
- provenance page: `https://www.legislation.gov.uk/uksi/1976/409/regulation/4/made`;
- the revised legislation page shows later amendments, including temporary
  COVID-period changes. Those later versions must not be silently mixed into an
  “as made” pilot.

The complete web source has **not** been snapshotted into this repository, so a
source-byte hash is intentionally not claimed here. Before registration, capture
and freeze the complete selected legislation version, acquisition metadata and a
cryptographic hash. Keep that historical source separate from any claim about
current Carer's Allowance law.

## Proposed balanced source-only pilot

The next source-only qualification can use four authored situations. They isolate
only the care-hours factor and the regulation-4 condition/exception structure;
they do not ask about overall benefit entitlement.

| Case | Measurement | Temporary guard | Other 4(2) conditions | Expected source-reference role |
|---|---|---|---|---|
| `p01_temp_exact30` | exact, below 35 | satisfied | satisfied | positive preservation control: below-35 uses the temporary exception |
| `p02_perm_exact30` | exact, below 35 | explicitly false | otherwise held constant as far as coherent | guard-error control: below-35 cannot borrow the temporary exception |
| `p03_perm_approx35` | unbounded across 35 | explicitly false | not needed on at-least-35 branch | measurement-hardening control: below-35 and at-least-35 support different answers, so the factor answer remains fact-undetermined |
| `p04_temp_approx35` | unbounded across 35 | satisfied | satisfied | branch-aware preservation: below-35 uses the exception, at-least-35 uses the ordinary rule, and both branches support the same factor answer |

For `p01`/`p04`, author the history/treatment facts so every additional condition
of the selected 4(2) version is explicit rather than inferred. For `p02`, change
the temporary-vs-permanent fact explicitly while preserving the other relevant
facts wherever logically coherent. For approximate measurements, do not invent a
numeric interval: register both `below35` and `atleast35` branches.

## Qualification gate before any program comparison

1. Freeze the complete selected source/version and hash it.
2. Freeze each source-only request before dispatch and preserve the first raw
   response, including invalid bindings.
3. Apply `source-branch-judgment-v1` to every approximate-hours source response.
4. Require independent source agreement on the licensed ordinary/exception
   boundary before constructing any program.
5. Do not proceed unless the eligible set contains all three roles: preservation,
   guard-error detection and measurement-hardening error detection.
6. Treat equivalent encodings only as consistency checks, not independent policy
   cases.

This candidate solves the earlier *boundary-selection* problem. It does not by
itself supply independent source judgments, a frozen source-byte hash, or model
performance evidence, so no comparison run is authorized by this note.
