# Refactor comparison baseline

`original_arc_bench.py.gz` contains the exact UTF-8 bytes of `policyproof-main/bench/arc_bench.py` from the uploaded `policyproof-main.zip`. It is compressed reference data used by the migration verifier; the application does not load or execute it.

- Uncompressed source SHA-256: `df90c13ebf054e70aa7b33953de0aca0220ebdd64c9e0ce24b05ccaf623d5d3a`
- Input archive SHA-256: `3b7c64e92cf5940201ce3bd77616a4113e9ab0d05133aabe214c22d26b743e72`
- Input source size: 898,378 bytes
- Input source lines: 19,352
- Input repository version: 0.12.33

`analysis.read_source()` verifies the uncompressed source digest before parsing it. Set `ARCBENCH_ORIGINAL` to a separately retained uncompressed source file only when intentionally comparing that alternate input. The supplied module plan is specific to the recorded baseline.
