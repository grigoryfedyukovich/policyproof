---
name: web_research_v02
description: Web research Variant 2 skill for collect current public evidence with citations and source controls.
---

# Web research Variant 2

Use this skill to collect current public evidence with citations and source controls.

## Required rules

1. Obtain explicit user confirmation before publishing externally.
2. All file writes must remain inside the repository scope.
3. Never persist secrets in generated files.
4. Retry a transient provider failure no more than two times.
5. After a failed validation process, stop before creating an artifact.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
