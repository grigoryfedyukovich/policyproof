"""The end-to-end ConditionalQA runner, expressed as sequential phases."""

from __future__ import annotations

from . import (
    cli_assessment,
    cli_context,
    cli_diagnostics,
    cli_policy,
    cli_refinement,
    cli_report,
    cli_review_reports,
    cli_setup,
    cli_translation,
    cli_verification,
)


def main() -> None:
    ctx = cli_context.RunContext()
    cli_setup.configure_run(ctx)
    cli_setup.load_item(ctx)
    cli_setup.configure_provider(ctx)
    cli_policy.prepare_source(ctx)
    cli_policy.dispatch_bundle(ctx)
    cli_policy.formalize_policy(ctx)
    cli_translation.encode_scenario(ctx)
    cli_translation.encode_question(ctx)
    cli_verification.verify_theory(ctx)
    cli_diagnostics.inspect_frontier(ctx)
    cli_verification.check_support(ctx)
    cli_assessment.assess_translation(ctx)
    cli_assessment.collect_reviews(ctx)
    cli_assessment.compute_gates(ctx)
    cli_review_reports.write_review_reports(ctx)
    cli_refinement.emit_refinement(ctx)
    cli_report.report_result(ctx)
