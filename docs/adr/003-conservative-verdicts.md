# ADR-003: Conservative verdict precedence

**Status:** Accepted

Impossible premises are detected before invalidity or validity. Ambiguity, unsupported language, excessive complexity, solver uncertainty, and independent-check discrepancies never become `VALID`. This intentionally trades recall for low false-positive approval risk.
