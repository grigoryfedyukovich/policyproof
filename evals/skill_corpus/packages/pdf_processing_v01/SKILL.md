---
name: pdf_processing_v01
description: PDF processing Variant 1 skill for inspect and transform PDF documents through approved tooling.
---

# PDF processing Variant 1

Use this skill to inspect and transform PDF documents through approved tooling.

## Required rules

1. Every created pdf document must carry a SHA-256 property.
2. Validate each created pdf document before completion.
3. Provide a user-visible download link for every created pdf document.
4. A passing lint run must precede artifact creation.
5. A checksum event must follow artifact creation.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
