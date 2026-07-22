---
name: solver_verification_v02
description: Solver verification Variant 2 skill for compile claims and validate solver-grounded findings.
---

# Solver verification Variant 2

Use this skill to compile claims and validate solver-grounded findings.

## Required rules

1. Provide a user-visible download link for every created verification bundle.
2. A passing lint run must precede artifact creation.
3. A checksum event must follow artifact creation.
4. Obtain explicit user confirmation before publishing externally.
5. All file writes must remain inside the repository scope.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
