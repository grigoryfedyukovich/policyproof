---
name: repository_release_v01
description: Repository release Variant 1 skill for prepare, validate, and publish versioned repository checkpoints.
---

# Repository release Variant 1

Use this skill to prepare, validate, and publish versioned repository checkpoints.

## Required rules

1. Before creating source archive, run the required test suite successfully.
2. Create a release tag only when the repository is in a clean state.
3. Never push the repository automatically.
4. Use container for the primary file-writing action.
5. Do not use an unapproved generic shell writer for the primary artifact.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
