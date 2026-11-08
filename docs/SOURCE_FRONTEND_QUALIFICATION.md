# Source frontend qualification procedure

Qualify the prospective frontend without provider calls before registering a
source-admission pilot. Save executed counts, failures, environment details and
generated evidence locally; do not commit validation reports or benchmark logs.

Run the source frontend controls with the repository environment:

```sh
.venv/bin/python -B -m pytest \
  tests/test_source_frontend_preflight.py \
  tests/test_source_frontend_admission.py \
  tests/test_source_frontend_pilot.py \
  tests/test_source_frontend_qualification.py \
  tests/test_source_frontend_review_regressions.py
```

Require coverage of:

- malformed operator declarations and corrected native skeletons;
- schema parity with the hash-pinned historical formula models and citation API;
- exact request/registration bytes, self hashes and callback request mutation;
- source inventory, cited requirements, independent review coverage and findings;
- full-question binding, output collisions and source-authored query rejection;
- Boolean source requirements and factual-only, type-correct conditional guards;
- nested operand errors and undeclared groups/enums;
- complete account restrictions/exceptions, whole-party limits and alternate routes;
- unknown facts retained in vocabulary rather than defaulted to false;
- exact attempt accounting on provider failures and preflight rejection;
- zero initial dispatches when source admission fails.

Run the affected solver-backed formula and commitment-repair suites when the
existing environment provides Z3. Keep frozen profile integrity checks enabled.
If a profile's registered source bytes differ from its repository files, report
that failure separately from live-tree tests; never refresh old hashes to create
a passing result. Exercise foreign-working-directory imports for new entrypoints
and verify that importing the prospective frontend does not load the solver stack.

These controls establish local representation and dispatch mechanics. They do
not prove English-source completeness, reviewer accuracy or live certified
coverage. A provider-neutral callback receiving a generation request is not a
completed native candidate assessment or a released answer. Live evaluation
requires separately frozen requests, complete source hypotheses, independent
references, all registered case denominators and actual model-call accounting.
