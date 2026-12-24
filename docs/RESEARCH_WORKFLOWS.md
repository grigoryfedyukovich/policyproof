# Research workflows

| Workflow | Interface | Inputs and outputs |
| --- | --- | --- |
| Supported offline verifier | [CLI and typed Python API](../README.md#public-verifier-interface) | One policy module and individual claims or an ordered batch. Returns a solver finding and evidence for each claim. |
| Supported synthetic replay | [Park example bundle](../examples/README.md) | Exact example bytes, manifest, and expected result. Replays with an installed wheel. |
| Supported historical source reconstruction | [Profile registry v2](../profiles/README.md) | Original source inventories and archived bytes. Verifies a fresh runtime for a selected profile. Scientific replay additionally needs the original study inputs. |
| Checkout-only research tooling | [Initial comparison](INITIAL_COMPARISON.md), [solver-first conversion](SOLVER_FIRST.md), and [combined portfolio replay](combined-portfolio-replay.md) | Protocol-specific inputs, recorded responses, and separately joined labels. Some workflows need operator data or explicitly configured providers. |
| Closed question-comparison pilot | [M5 result and artifact availability](DATA_AVAILABILITY.md#reproduction-status) | The blinded pilot closed as inconclusive. The comparison and replay code are public and the original case evidence is operator-held. |
| Historical experiments | [Profile catalog](HISTORICAL_PROFILES.md) and [protocol history](../CHANGELOG.md) | Versioned controllers and outputs. Use the recorded source profile and commands. Several versioned components still supply code to later protocols. |

The [case-study roadmaps](opportunities/README.md) describe proposed academic, statutory, and access-control evaluations and their finite controls.

The installable package is under `backend/app/`. Experimental runners, reporting, provider transport, and scoring are checkout tools under `bench/`. The profile registry preserves existing versioned implementations within that tree and reconstructs their source in isolated directories.

The release tooling builds a small verifier wheel and a separate synthetic replay ZIP. Run regression tests, installed-wheel checks, and historical replay locally using the locked environments and commands in [Contributing](../CONTRIBUTING.md#validate-a-research-release). The full checkout retains corpus fixtures and historical source archives for regression coverage. See [Data availability](DATA_AVAILABILITY.md) before assembling or distributing any larger bundle.
