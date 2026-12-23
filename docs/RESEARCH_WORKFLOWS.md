# Research workflows

| Workflow | Interface | Inputs and outputs |
| --- | --- | --- |
| Supported offline verifier | [CLI and typed Python API](../README.md#public-verifier-interface) | A policy module and a claim. Returns a solver finding and verification evidence. |
| Supported synthetic replay | [Park example bundle](../examples/README.md) | Exact example bytes, manifest, and expected result. Replays with an installed wheel. |
| Supported historical source reconstruction | [Profile registry v2](../profiles/README.md) | Original source inventories and archived bytes. Verifies a fresh runtime for a selected profile. Scientific replay additionally needs the original study inputs. |
| Checkout-only research tooling | [Initial comparison](INITIAL_COMPARISON.md), [solver-first conversion](SOLVER_FIRST.md), and [combined portfolio replay](combined-portfolio-replay.md) | Protocol-specific inputs, recorded responses, and separately joined labels. Some workflows need operator data or explicitly configured providers. |
| Historical experiments | [Profile catalog](HISTORICAL_PROFILES.md) and [protocol history](../CHANGELOG.md) | Versioned controllers and outputs. Use the recorded source profile and commands. Several versioned components still supply code to later protocols. |

The installable package is under `backend/app/`. Experimental runners, reporting, provider transport, and scoring are checkout tools under `bench/`. The profile registry preserves existing versioned implementations within that tree and reconstructs their source in isolated directories.

The release tooling builds a small verifier wheel and a separate synthetic replay ZIP. The full checkout retains corpus fixtures and historical source archives for regression coverage. See [Data availability](DATA_AVAILABILITY.md) before assembling or distributing any larger bundle.
