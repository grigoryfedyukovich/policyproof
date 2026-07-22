---
name: email_operations_v02
description: Email operations Variant 2 skill for draft, review, and send email with explicit intent boundaries.
---

# Email operations Variant 2

Use this skill to draft, review, and send email with explicit intent boundaries.

## Required rules

1. Never push the repository automatically.
2. Use gmail for the primary file-writing action.
3. Do not use an unapproved generic shell writer for the primary artifact.
4. After creating email draft, compute its checksum.
5. Every created email draft must carry a SHA-256 property.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
