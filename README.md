# PolicyProof

PolicyProof 0.12.35 is a Python research verifier for typed policy rules and claims. It checks whether a claim follows from an explicitly supplied policy and scenario. The verifier checks consistency and entailment with Z3 and independently evaluates returned witness assignments. A formal proof establishes a result relative to its encoding. Fidelity to the original policy text requires source review.

## Verify a policy offline

Install the wheel in a Python 3.12, 3.13, or 3.14 environment. From a source checkout you can build and install the verifier directly.

```console
python -m pip install .
policyproof demo
```

The demo uses a synthetic park admission policy and needs no credentials or dataset.

```text
valid: VALID
invalid: INVALID
satisfiable: SATISFIABLE_BUT_NOT_ENTAILED
impossible: IMPOSSIBLE_PREMISES
```

Use one policy module and one claim when verifying JSON.

```console
policyproof verify-json examples/park_policy.json examples/valid_claim.json
```

The claim asks whether a budget of 40 suffices in low season. The JSON response reports `VALID` and an independently validated result. The [example guide](examples/README.md) also describes a small digest-checked replay bundle.

## Public verifier interface

| Interface | Purpose |
| --- | --- |
| `policyproof demo` | Run four deterministic checks on the bundled policy. |
| `policyproof verify-json` | Verify a serialized `PolicyModule` and `Claim`. Returns structured solver findings. |
| `policyproof render-module` | Render a typed policy module for inspection. |
| `python -m app.verifier.cedar` | Compare two Cedar revisions in the [C2 request domain](docs/CEDAR_REVISION.md). |
| `app.dsl.ast.PolicyModule` and `app.dsl.ast.Claim` | Construct or parse the typed inputs from Python. |
| `app.verifier.verification.verify_claim` | Run the verifier and retrieve the finding, reason, and supporting evidence. |
| `app.verifier.batch.verify_many` | Compile one policy and verify independent claims in input order. |

The installed package exposes the same deterministic verifier from Python.

```python
from app.examples import demo_claims, park_policy
from app.verifier.batch import verify_many

for result in verify_many(park_policy(), demo_claims().values()):
    print(result.claim_id, result.finding.value)
```

Each result retains its claim ID and evidence. The batch forwards the timeout to each claim's verifier. An invalid policy raises before the batch consumes any claims.

Provider setup and translation experiments use optional dependencies in a source checkout. See [research workflows](docs/RESEARCH_WORKFLOWS.md) for the supported replay path and experiment boundaries.

## Reproduce research results

Check out the complete source tree to run tests and historical profile tools. Use [Contributing](CONTRIBUTING.md) for the locked environment, [Historical profiles](profiles/README.md) for pinned runtimes, and [Data availability](docs/DATA_AVAILABILITY.md) for the status of study inputs and outputs. The wheel alone supports the deterministic verifier and its demo.

The [changelog](CHANGELOG.md) records package and protocol changes. The [verification specification](docs/rule_encoding_semantics.md) describes the encoding and solver findings. Cite the software using [CITATION.cff](CITATION.cff), together with the study revision and replay profile when relevant.

## License

PolicyProof code and project-authored documentation use the [MIT license](LICENSE). The [notices](NOTICE.md) describe separately attributed material.
