# Retired historical artifacts

`retired-artifacts.zip` preserves 66 original files removed from, or superseded
in, the active documentation tree: refactor validation output, dated audit
evidence, a migration diff, and four historical documentation versions.

Every member retains the exact size and SHA-256 in
[`../base-stage2-manifest.json`](../base-stage2-manifest.json). That manifest,
the profile registry and all ten effective profile identities are unchanged.
The archive is a required historical source fixture, not a place for new logs.

`bench/policyproof_profiles.py` reads archived documentation before live files
when constructing a historical runtime. It validates member paths, rejects
duplicates/symlinks/unregistered members, and checks sizes and hashes against
the original inventory. Application/backend source cannot be supplied through
this documentation archive. Materialized runtimes restore the original paths.

Inspect with `unzip -l profiles/base-stage2/retired-artifacts.zip`. To reproduce
a historical tree, use the normal profile `materialize` command; do not extract
the archive over the live checkout. See
[the profile runbook](../../docs/HISTORICAL_PROFILES.md).
