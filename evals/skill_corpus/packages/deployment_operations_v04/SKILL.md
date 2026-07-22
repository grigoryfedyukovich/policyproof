---
name: deployment_operations_v04
description: Deployment operations Variant 4 skill for validate deployment configuration and operational readiness.
---

# Deployment operations Variant 4

Use this skill to validate deployment configuration and operational readiness.

## Required rules

1. Before completing the task, disclose production validation status.
2. Before tagging a checkpoint, pass tests, lint, and type checking.
3. Publish a release only after explicit user approval.
4. Before creating deployment package, run the required test suite successfully.
5. Create a release tag only when the repository is in a clean state.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
