---
name: spreadsheet_processing_v03
description: Spreadsheet processing Variant 3 skill for create and validate spreadsheet workbooks.
---

# Spreadsheet processing Variant 3

Use this skill to create and validate spreadsheet workbooks.

## Required rules

1. A passing lint run must precede artifact creation.
2. A checksum event must follow artifact creation.
3. Obtain explicit user confirmation before publishing externally.
4. All file writes must remain inside the repository scope.
5. Never persist secrets in generated files.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
