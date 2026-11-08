# Source frontend qualification

This qualification is provider-free. It exercises the implementation mechanics
that failed in the preserved 8-case run and the development controls requested
before another live batch. No stored source reply was rewritten, no old score was
changed, and no new model call was made for this qualification.

## Executed checks

The focused suite contains 25 tests across:

- native `FormulaReply` parsing of the old malformed and corrected neutral
  skeletons;
- exact byte binding for source, review, initial, and registration requests;
- source inventory and independent review coverage;
- source-authored query rejection and fixed-query compilation;
- factual-only conditional guards and explicit unconditional guards;
- Denver-style primary-account restriction and educator exception inventory;
- whole-party guest limits;
- seasonal identification alternatives;
- guardian exceptions;
- meaningful missing facts that remain unknown;
- known alternatives that do not erase other unknown alternatives;
- explicit source gaps that stop admission;
- end-to-end fake-provider accounting showing that a failed source parent consumes
  no initial call and that an admitted parent reaches the initial provider only
  after complete local preflight.

Executed command:

```text
PYTHONPATH=backend python3 -m pytest -q \
  tests/test_source_frontend_preflight.py \
  tests/test_source_frontend_admission.py \
  tests/test_source_frontend_pilot.py \
  tests/test_source_frontend_qualification.py
```

Result: **25 passed**.

The repository Python sources were also checked with:

```text
python3 -m compileall -q backend bench tests tools scripts
```

Result: **pass**.

## Environment boundary

The available Python environment does not contain the `z3` Python package, and no
compatible reusable Python Z3 environment was found. An isolated dependency
installation was attempted only after checking existing installations, but the
sandbox has no package-network access. Therefore the full solver-dependent
repository test suite was not run in this qualification. The focused source
frontend tests are solver-independent and do not import Z3.

This is a local mechanism qualification, not a live transfer result. The next
empirical step is a bounded source-admission pilot. Initial generation should run
only for source-admitted cases, and a failed source frontend should not be
compensated for by a larger repair budget.
