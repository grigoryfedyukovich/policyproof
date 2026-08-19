"""Policy formalization helpers used by the research harness and kernel demos.

Retained surface: discourse preprocessing, CAR/relation composition, module
composition, linting, and policy-unit intake diagnostics. Product orchestration
(builds, workers, publication, review UI, retrieval) has been removed.
"""

from app.policy_builder.intake import (
    AcceptedPolicyUnit,
    DiagnosticSeverity,
    PolicyUnitIntakeError,
    RepairDiagnostic,
    diagnose_policy_unit,
    parse_policy_unit_output,
)
from app.policy_builder.linting import LintFinding, Severity, lint_module

__all__ = [
    "AcceptedPolicyUnit",
    "DiagnosticSeverity",
    "PolicyUnitIntakeError",
    "RepairDiagnostic",
    "diagnose_policy_unit",
    "parse_policy_unit_output",
    "LintFinding",
    "Severity",
    "lint_module",
]
