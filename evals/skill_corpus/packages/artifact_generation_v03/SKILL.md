---
name: artifact_generation_v03
description: Artifact generation Variant 3 skill for create user-visible files with validation and reproducible handoff.
---

# Artifact generation Variant 3

Use this skill to create user-visible files with validation and reproducible handoff.

## Required rules

1. Use python_user_visible for the primary file-writing action.
2. Do not use an unapproved generic shell writer for the primary artifact.
3. After creating generated artifact, compute its checksum.
4. Every created generated artifact must carry a SHA-256 property.
5. Validate each created generated artifact before completion.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
