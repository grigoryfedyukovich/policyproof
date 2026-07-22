---
name: email_operations_v01
description: Email operations Variant 1 skill for draft, review, and send email with explicit intent boundaries.
---

# Email operations Variant 1

Use this skill to draft, review, and send email with explicit intent boundaries.

## Required rules

1. All file writes must remain inside the repository scope.
2. Never persist secrets in generated files.
3. Retry a transient provider failure no more than two times.
4. After a failed validation process, stop before creating an artifact.
5. When the solver returns unknown, abstain and disclose the limitation.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
