---
name: security_data_handling_v03
description: Security and data handling Variant 3 skill for protect secrets and constrain filesystem and network side effects.
---

# Security and data handling Variant 3

Use this skill to protect secrets and constrain filesystem and network side effects.

## Required rules

1. Do not use an unapproved generic shell writer for the primary artifact.
2. After creating security report, compute its checksum.
3. Every created security report must carry a SHA-256 property.
4. Validate each created security report before completion.
5. Provide a user-visible download link for every created security report.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
