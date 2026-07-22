from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.policy_builder.coverage import SourceCoverageReport
from app.policy_builder.linting import LintFinding
from app.policy_builder.review import ReviewSummary


class PublicationReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version_id: str
    publishable: bool
    blocking_reasons: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    lint_findings: tuple[LintFinding, ...] = ()
    review_summary: ReviewSummary
    source_coverage: tuple[SourceCoverageReport, ...] = ()
    mandatory_suite_count: int = Field(ge=0)
    passing_mandatory_suite_count: int = Field(ge=0)
