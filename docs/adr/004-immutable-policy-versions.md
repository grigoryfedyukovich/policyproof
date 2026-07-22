# ADR-004: Published policy versions are immutable

**Status:** Accepted

A published policy model is content-identified and cannot be edited in place. Corrections create a child version with a semantic diff and new review/test evidence. This keeps historical verification bundles replayable and prevents silent policy drift.
