---
name: spreadsheet_processing_v02
description: Spreadsheet processing Variant 2 skill for create and validate spreadsheet workbooks.
---

# Spreadsheet processing Variant 2

Use this skill to create and validate spreadsheet workbooks.

## Required rules

1. Publish a release only after explicit user approval.
2. Before creating spreadsheet, run the required test suite successfully.
3. Create a release tag only when the repository is in a clean state.
4. Never push the repository automatically.
5. Use spreadsheet_tool for the primary file-writing action.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
