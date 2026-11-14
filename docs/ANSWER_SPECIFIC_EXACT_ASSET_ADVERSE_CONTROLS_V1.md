# Exact primary-asset adverse controls V1

The adverse suite for `answer_specific_asset_evidence` covers malformed primary UUIDs, a returned asset with the wrong ID, a wrong artwork association, missing and blank asset credit lines, unrelated metadata-level CC0, fetch failure, and response-size failure. All of these remain unresolved and never trigger a second fetch.

Two controls deliberately preserve evidence without interpreting it. An explicit negative-looking credit line is captured but does not mechanically become `NO`; a separate policy mapping is required. Likewise, a work-level `is_public_domain` signal that appears to conflict with an image-level credit line is retained verbatim in the two frozen records. The acquisition status may be `acquired` because the bytes and identity join are valid, but there is still no policy answer in the acquisition record. This keeps semantic conflict from being silently collapsed into a binary verdict.

The resolver therefore distinguishes acquisition success from proposition resolution. Missing evidence remains unknown, and apparently conflicting evidence remains available to the downstream bounded entailment and independent-review stages rather than being adjudicated inside the fetcher.
