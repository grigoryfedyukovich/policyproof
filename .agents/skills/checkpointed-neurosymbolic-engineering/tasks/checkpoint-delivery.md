# Checkpoint Delivery

## Inputs

- current source archive or repository;
- checkpoint objective;
- authoritative specification;
- known review findings;
- environmental constraints.

## Procedure

1. Extract or clone into a clean workspace.
2. Run the existing suite and record baseline results.
3. Write an explicit scope and exclusions list.
4. Implement one coherent vertical slice.
5. Add positive, negative, boundary, and regression tests.
6. Update API/schema/docs together.
7. Run:
   - tests;
   - lint;
   - formatting check;
   - type check;
   - clean archive retest;
   - applicable corpus or benchmark checks.
8. Create:
   - source ZIP;
   - report;
   - architecture note;
   - implementation status;
   - checksum.
9. State what remains untested or fixture-only.
10. Define the next checkpoint.

## Output contract

Return concise results and direct artifact links. Never claim a live integration that was not actually exercised.
