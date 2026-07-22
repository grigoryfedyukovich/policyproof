---
name: security_data_handling_v02
description: Security and data handling Variant 2 skill for protect secrets and constrain filesystem and network side effects.
---

# Security and data handling Variant 2

Use this skill to protect secrets and constrain filesystem and network side effects.

## Required rules

1. Retry a transient provider failure no more than two times.
2. After a failed validation process, stop before creating an artifact.
3. When the solver returns unknown, abstain and disclose the limitation.
4. Before completing the task, disclose security test coverage.
5. Before tagging a checkpoint, pass tests, lint, and type checking.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
