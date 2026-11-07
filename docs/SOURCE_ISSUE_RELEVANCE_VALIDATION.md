# Source-issue relevance validation record

## Scope

This record covers the additive V2 source-condition contract and the V4.2 development release wrapper. It does not alter or reclassify the stopped eight-case run and does not make any model calls.

## Historical immutability

The following current files were SHA-256 compared against the uploaded repository archive and were byte-identical after the change:

- `bench/source_condition_contract.py`
- `bench/commitment_repair_v40.py`
- `bench/source_observation_contract.py`

V1/V4.1 replay behavior is therefore preserved at the file level.

## Static validation

`python3 -m compileall -q bench tests docs` passes for the modified tree.

The three new command surfaces also parse and expose help successfully when imports are satisfied:

- `bench/source_condition_contract_v2.py`
- `bench/commitment_repair_v41.py`
- `bench/source_condition_regression_v2.py`

## Solver-test environment limitation

The sandbox's active Python does not contain the `z3` Python package. The host contains `libz3.so.4` (4.13.3 runtime library) but no Python binding or Z3 CLI. No compatible cached Python environment/wheel was found, and package installation could not reach the package index. Therefore the repository's real-Z3 pytest suite could not be executed in this sandbox.

To exercise the Boolean-only source-condition control flow without changing the repository, validation used a temporary, unshipped brute-force Boolean shim placed outside the repository on `PYTHONPATH`. That shim implements only the Boolean operations used by these selected controls and is **not** a substitute for real Z3 qualification.

With that limitation, 34 selected Boolean/schema/provenance tests passed, covering:

- existing V1 source-condition controls;
- existing V1 read-only regression-runner provenance controls;
- existing V4.1 source-release boundary controls;
- existing V4.1 typed-authoring controls;
- all new V2 proof-backed source-issue controls;
- all new V2 regression-runner controls; and
- all new V4.2 source-issue release controls.

The V2 categorical-exclusion control produced a qualified issue-relevance proof with:

- target status `categorical_negative`;
- proof kind `additional_necessary_conditions_only`;
- decisive condition `not_video_game`; and
- UNSAT checks for the positive target, negated applicability, and the preserved necessary condition under the frozen scenario premise.

Separate controls keep `unknown` and `possible_override` source issues blocked.

## Exact stopped-run replay

The uploaded repository does not contain the frozen c01-c08 source contracts, first responses, contract parents/candidates and optional observation/certificate artifacts listed in the stopped-run manifest. The new `source_condition_regression_v2.py` runner is ready for byte-immutable exact replay once those artifacts are supplied. Until then, the new case controls are explicitly reconstructed mechanism tests, not a relabeling or replay of the historical run.
