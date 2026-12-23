# Contributing to PolicyProof

Preserve the typed DSL, finding semantics, solver checks, independent evaluation, and historical profile identities. Put experimental I/O, provider calls and scoring in checkout tools under `bench/`. Record changes to the wire format or semantic hashes in the changelog.

## Set up the source checkout

Use Python 3.12, 3.13, or 3.14. Run commands from the repository root.

```console
python -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes -r requirements-dev.lock
python -m pip install --no-deps --no-build-isolation -e .
python -m pip check
POLICYPROOF_LLM_PROVIDER=disabled python -m pytest -ra -o tmp_path_retention_policy=failed
```

The lock covers the core dependencies, all development extras including PDF fixtures, and the build tools. For unpinned development, install `.[dev]`. The older `requirements.txt` contains only two historical core pins.

Regenerate the lock after a dependency change using uv against the public package index.

```console
python -c 'import tomllib; print("\n".join(tomllib.load(open("pyproject.toml", "rb"))["build-system"]["requires"]))' |
  uv pip compile --python-version 3.12 --universal --generate-hashes --no-header --extra dev pyproject.toml - -o requirements-dev.lock
```

## Validate a research release

```console
python -m scripts.research_release profiles
python -m scripts.research_release bundle dist/policyproof-synthetic-replay.zip
python -m pip wheel --no-deps --no-build-isolation . --wheel-dir dist
```

The profile check validates both registries and verifies each v2 profile in a fresh temporary runtime. The bundle packages only the authored park example, its replay, and attribution. To validate the wheel, install it in a separate environment and run the checker from another directory. Replace the path with the absolute location of your checkout.

```console
python -m pip install /path/to/policyproof/dist/policyproof-0.12.35-py3-none-any.whl
python -m pip check
python -I /path/to/policyproof/scripts/research_release.py wheel /path/to/policyproof/dist/policyproof-0.12.35-py3-none-any.whl
```

The checker compares installed version metadata, wheel contents, the four demo findings, the single-claim JSON result, and malformed-input handling. GitHub Actions runs checkout and wheel checks on Python 3.12 and 3.14.

For each change, explain the behavior affected, add regression coverage where needed, and keep generated reports and benchmark evidence local. Preserve historical source bytes before editing a file pinned by a profile. See the [workflow index](docs/RESEARCH_WORKFLOWS.md) and [profile guide](profiles/README.md).
