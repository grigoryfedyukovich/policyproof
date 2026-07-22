# ADR-002: Canonical typed AST is the normative DSL

**Status:** Accepted

The canonical JSON/Pydantic AST is the normative representation. Structured English and SMT-LIB are deterministic projections. This avoids parsing arbitrary generated syntax and supports stable hashing, validation, UI editing, solver compilation, and evidence replay from one source of truth.
