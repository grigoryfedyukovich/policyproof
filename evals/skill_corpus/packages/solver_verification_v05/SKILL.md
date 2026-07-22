---
name: solver_verification_v05
description: Solver verification Variant 5 skill for compile claims and validate solver-grounded findings.
---

# Solver verification Variant 5

Use this skill to compile claims and validate solver-grounded findings.

## Required rules

1. Before tagging a checkpoint, pass tests, lint, and type checking.
2. Publish a release only after explicit user approval.
3. Before creating verification bundle, run the required test suite successfully.
4. Create a release tag only when the repository is in a clean state.
5. Never push the repository automatically.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
