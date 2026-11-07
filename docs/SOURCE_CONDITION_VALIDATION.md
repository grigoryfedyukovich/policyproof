# Source-condition boundary validation — local development evidence

## Scope

This validation covers only the new frozen source-condition boundary, V4.0 release wrapper, review-accountability schema, offline regression harness, and reconstructed mechanism controls. It does **not** rerun the exposed 18-case cohort and it makes no live model calls.

The uploaded repository does not contain the frozen raw/native pilot artifacts for train-1694, train-158, train-1572, train-1448, or train-395. Therefore the exact historical acceptance gate cannot be claimed from this checkout. The regression runner is present so those exact byte-frozen fixtures can be replayed later without changing them.

## Integrity of the historical path

A fresh extraction of the uploaded ZIP was compared to the working tree. The only changes are the new source-condition implementation/tests/docs and this changelog entry. No original file was removed.

The following critical historical files are byte-identical to the uploaded archive:

| File | SHA-256 |
| --- | --- |
| `bench/commitment_repair_v39.py` | `82c8068bc61424bcdfd815c070b47ec3d5765e644e009b710dd56de469d86ef4` |
| `bench/commitment_repair_v39_semantics.py` | `1decfc63ff3a3371f31de02561141859922ee356e2c7f4fe3d2b2ae2d97b7582` |
| `bench/source_fidelity_review_v3.py` | `581a0125e274049efdda745730b511870fbb788bbc248428ac0e01dda4827e76` |
| `bench/care_scope_controls_v2.py` | `49e8c65a153c812aeb33ef6837bc77819aaf43053f0f8b2162fb797e621efb60` |
| `bench/repair_evaluation_v2.py` | `e8eeccb9fcef9f38986345bb9090dacb760620341930f822b6e5ccd0737bffbf` |

## Local checks

`python3 -m compileall` succeeds for all new modules and tests.

Eighteen new focused tests pass in the available environment. The nine structural/release/regression tests use the installed Python/Pydantic stack. The nine executable Boolean mechanism tests are run with a temporary exhaustive finite-Boolean test backend because this execution environment does not contain the repository's `z3-solver>=4.13,<5` dependency and no reusable Z3 installation was found. That test backend enumerates Boolean assignments and is not shipped in the repository.

Covered mechanisms include:

- replay-valid mathematical YES separated from source qualification;
- litigation-friend conflicting-interest and fair/competent counterworlds;
- ordinary care threshold plus admitted temporary-continuation exception;
- inapplicable, contradictory, and tautological guards that cannot disable an obligation vacuously;
- source predicates absent from the broken parent but frozen before repair and required in the child;
- petition timing with timely, late, permitted-late, and unknown-anchor worlds;
- V4.0 release withholding and parent-preservation shape;
- review findings bound to fixed target modality, included commitment, and executable source test/unresolved interpretation;
- exact-vs-reconstructed regression provenance and immutable fixture hashing.

Because native Z3 is absent here, this is not a substitute for rerunning the same focused tests under the repository's declared solver dependency before promotion. In particular, no claim is made that the exact frozen train-1694/care replies have passed the new boundary until those artifacts are supplied and replayed with `bench/source_condition_regression.py`.

## Promotion boundary

Do not run the five-case live pilot yet. Promotion requires, in order:

1. rerun the focused suite with the declared native Z3 dependency;
2. supply and hash-bind the actual frozen pilot artifacts;
3. show that the exact litigation-friend and care failures are blocked while the exact positive controls retain their intended releases;
4. require nonvacuous source-condition checks throughout;
5. only then authorize fresh live responses with contracts frozen before dispatch.
