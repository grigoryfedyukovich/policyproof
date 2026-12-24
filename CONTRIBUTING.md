# Contributing to PolicyProof

Preserve the typed DSL, finding semantics, solver checks, independent evaluation, and historical profile identities. Put experimental I/O, provider calls and scoring in checkout tools under `bench/`. Record changes to the wire format or semantic hashes in the changelog.

## Set up the source checkout

Run verification locally from the root of a Git checkout. Some replay tests read the checked-out Git revision. Use a fresh virtual environment for each interpreter. Python 3.12, 3.13, and 3.14 are supported. The release checks were exercised on CPython 3.12.13 and 3.14.7.

```console
python -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes -r requirements-dev.lock
python -m pip install --no-deps --no-build-isolation -e .
python -m pip check
export POLICYPROOF_LLM_PROVIDER=disabled PYTHONNOUSERSITE=1
python -m pytest --collect-only -q
policyproof_test_tmp="$(mktemp -d /tmp/policyproof-tests.XXXXXX)"
python -m pytest -ra --basetemp "$policyproof_test_tmp/pytest" \
  -o tmp_path_retention_policy=failed -o tmp_path_retention_count=5
```

The hash-locked development environment covers the verifier, all development extras, and the build tools. To install using cached distributions, add `--no-index --find-links /path/to/locked-wheels` to the first install command. Keep pytest's temporary directory outside the checkout so replay fixtures can create independent child runs. The regression summary names any optional archives needed by skipped tests.

| Role | Tested version |
| --- | --- |
| DSL validation | Pydantic 2.14.4, pydantic-core 2.50.5 |
| Solvers | z3-solver 4.16.0.0, cvc5 1.5.0 |
| Test and PDF fixtures | pytest 9.2.0, pypdf 6.21.4 |
| Build tools | setuptools 84.2.1, wheel 0.48.0 |

The remaining tested dependency versions and their hashes are in [requirements-dev.lock](requirements-dev.lock). For unpinned development, install `.[dev]`. The older `requirements.txt` contains two historical core pins.

Regenerate the lock after a dependency change using uv against the public package index.

```console
python -c 'import tomllib; print("\n".join(tomllib.load(open("pyproject.toml", "rb"))["build-system"]["requires"]))' |
  uv pip compile --python-version 3.12 --universal --generate-hashes --no-header --extra dev pyproject.toml - -o requirements-dev.lock
```

## Validate a research release

Run the regression suite and these release checks on each target interpreter. GitHub Actions is outside the release and research requirements. The workflow file has only a manual dispatch trigger.

```console
python -m scripts.research_release profiles
```

The profile check validates both registries and verifies each v2 profile in a fresh temporary runtime. Use a new temporary directory to build the wheel and bundle. The wheel environment resolves the package's runtime dependencies from the hash-checked dependency cache.

```console
policyproof_source="$PWD"
policyproof_work="$(mktemp -d /tmp/policyproof-release.XXXXXX)"
python -m pip download --require-hashes --only-binary=:all: \
  -r requirements-dev.lock --dest "$policyproof_work/dependencies"
python -m pip wheel --no-deps --no-build-isolation . --wheel-dir "$policyproof_work/dist"
python -m scripts.research_release bundle "$policyproof_work/park.zip"
python -m venv "$policyproof_work/wheel-env"
policyproof_wheel_python="$policyproof_work/wheel-env/bin/python"
(
  set -e
  cd "$policyproof_work"
  "$policyproof_wheel_python" -m pip install --no-index --find-links dependencies dist/policyproof-*.whl
  "$policyproof_wheel_python" -m pip check
  "$policyproof_wheel_python" -I "$policyproof_source/scripts/research_release.py" wheel dist/policyproof-*.whl
  "$policyproof_wheel_python" -m zipfile -e park.zip park
  cd park
  "$policyproof_wheel_python" -I examples/replay.py
)
```

For an offline run, populate a local wheelhouse from the hash lock on the target platform and interpreter in advance. Add `--no-index --find-links /path/to/locked-wheels` to the download command to populate the temporary cache from that wheelhouse. The wheel checker verifies package layout, license notices, the batch API, the four demo findings, and single-claim JSON handling. The separate park replay checks its input digests and expects `VALID`.

For each change, explain the behavior affected, add regression coverage where needed, and keep generated reports and benchmark evidence local. Preserve historical source bytes before editing a file pinned by a profile. See the [workflow index](docs/RESEARCH_WORKFLOWS.md) and [profile guide](profiles/README.md).
