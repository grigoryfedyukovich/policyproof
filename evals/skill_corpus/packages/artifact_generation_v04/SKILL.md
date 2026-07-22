---
name: artifact_generation_v04
description: Artifact generation Variant 4 skill for create user-visible files with validation and reproducible handoff.
---

# Artifact generation Variant 4

Use this skill to create user-visible files with validation and reproducible handoff.

## Required rules

1. Never persist secrets in generated files.
2. Retry a transient provider failure no more than two times.
3. After a failed validation process, stop before creating an artifact.
4. When the solver returns unknown, abstain and disclose the limitation.
5. Before completing the task, disclose artifact validation limits.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
