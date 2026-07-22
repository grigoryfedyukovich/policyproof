# ADR-005: Synthetic evidence is segregated from empirical claims

**Status:** Accepted

Generated queries, fixture annotations, and replay providers are valuable engineering tests but cannot support claims about live-model accuracy, real-domain soundness, or independent human agreement. Artifact metadata and release gates preserve this distinction explicitly.
