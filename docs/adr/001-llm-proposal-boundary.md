# ADR-001: LLM output is a proposal, never solver authority

**Status:** Accepted

LLM output must conform to a closed structured schema, reference only supplied vocabulary, bind to exact source spans or a policy semantic hash, and pass deterministic validation before it can influence a solver. The model cannot emit executable code or solver syntax as an authority.

This preserves auditability and ensures probabilistic translation errors become review, ambiguity, or rejection states rather than logical approvals.
