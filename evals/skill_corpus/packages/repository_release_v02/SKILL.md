---
name: repository_release_v02
description: Repository release Variant 2 skill for prepare, validate, and publish versioned repository checkpoints.
---

# Repository release Variant 2

Use this skill to prepare, validate, and publish versioned repository checkpoints.

## Required rules

1. A checksum event must follow artifact creation.
2. Obtain explicit user confirmation before publishing externally.
3. All file writes must remain inside the repository scope.
4. Never persist secrets in generated files.
5. Retry a transient provider failure no more than two times.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
