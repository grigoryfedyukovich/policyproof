---
name: deployment_operations_v01
description: Deployment operations Variant 1 skill for validate deployment configuration and operational readiness.
---

# Deployment operations Variant 1

Use this skill to validate deployment configuration and operational readiness.

## Required rules

1. Validate each created deployment package before completion.
2. Provide a user-visible download link for every created deployment package.
3. A passing lint run must precede artifact creation.
4. A checksum event must follow artifact creation.
5. Obtain explicit user confirmation before publishing externally.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
