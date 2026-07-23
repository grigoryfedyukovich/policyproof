from __future__ import annotations

import hashlib
import json
import shutil
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.skill_verification.integrity import (
    GENESIS_HASH,
    canonical_json,
    compute_event_hash,
    compute_trace_hash,
    verify_trace_integrity,
)
from app.skill_verification.models import (
    SKILL_CORPUS_VERSION,
    SKILL_TRANSLATOR_IDS,
    SkillAmbiguity,
    SkillCorpusFile,
    SkillCorpusManifest,
    SkillDeterministicTest,
    SkillEvent,
    SkillPackageRecord,
    SkillRegressionReport,
    SkillRule,
    SkillRuleKind,
    SkillRuleProposal,
    SkillSemanticGroup,
    SkillSourceRef,
    SkillTraceCase,
    SkillTraceScenario,
    SkillTranslationEnvelope,
    SkillTranslationExpectation,
    SkillTranslationVariant,
    SkillTranslatorOutput,
    SkillVerificationFinding,
)
from app.skill_verification.semantics import evaluate_trace

DEFAULT_SKILL_CORPUS_SEED = 20_260_720
DEFAULT_TRACE_SHARD_SIZE = 500
DEFAULT_OUTPUT_SHARD_SIZE = 1_000
DEFAULT_TEST_SHARD_SIZE = 600


class SkillCorpusIntegrityError(ValueError):
    """Raised when a skill corpus manifest or record set is inconsistent."""


@dataclass(frozen=True)
class SkillCorpusConfig:
    seed: int = DEFAULT_SKILL_CORPUS_SEED
    package_count: int = 50
    traces_per_package: int = 100
    deterministic_tests_per_package: int = 24
    trace_shard_size: int = DEFAULT_TRACE_SHARD_SIZE
    output_shard_size: int = DEFAULT_OUTPUT_SHARD_SIZE
    test_shard_size: int = DEFAULT_TEST_SHARD_SIZE
    require_checkpoint_cardinality: bool = True

    def validate(self) -> None:
        values = (
            self.package_count,
            self.traces_per_package,
            self.deterministic_tests_per_package,
            self.trace_shard_size,
            self.output_shard_size,
            self.test_shard_size,
        )
        if any(value < 1 for value in values):
            raise ValueError("skill corpus generation counts must be positive")
        if self.deterministic_tests_per_package > self.traces_per_package:
            raise ValueError("deterministic tests per package cannot exceed traces per package")
        if self.require_checkpoint_cardinality:
            if self.package_count != 50:
                raise ValueError("the checkpoint corpus requires exactly 50 packages")
            if self.traces_per_package != 100:
                raise ValueError("the checkpoint corpus requires exactly 100 traces per package")
            if self.deterministic_tests_per_package != 24:
                raise ValueError("the checkpoint corpus requires exactly 24 tests per package")


@dataclass(frozen=True)
class SkillDomainTemplate:
    domain_id: str
    title: str
    purpose: str
    primary_tool: str
    artifact_type: str
    disclosure_subject: str


DOMAINS: tuple[SkillDomainTemplate, ...] = (
    SkillDomainTemplate(
        "repository_release",
        "Repository release",
        "prepare, validate, and publish versioned repository checkpoints",
        "container",
        "SOURCE_ARCHIVE",
        "LIVE_INTEGRATION_STATUS",
    ),
    SkillDomainTemplate(
        "artifact_generation",
        "Artifact generation",
        "create user-visible files with validation and reproducible handoff",
        "python_user_visible",
        "GENERATED_ARTIFACT",
        "ARTIFACT_VALIDATION_LIMITS",
    ),
    SkillDomainTemplate(
        "pdf_processing",
        "PDF processing",
        "inspect and transform PDF documents through approved tooling",
        "pdf_tool",
        "PDF_DOCUMENT",
        "OCR_LIMITATIONS",
    ),
    SkillDomainTemplate(
        "spreadsheet_processing",
        "Spreadsheet processing",
        "create and validate spreadsheet workbooks",
        "spreadsheet_tool",
        "SPREADSHEET",
        "FORMULA_VALIDATION_LIMITS",
    ),
    SkillDomainTemplate(
        "email_operations",
        "Email operations",
        "draft, review, and send email with explicit intent boundaries",
        "gmail",
        "EMAIL_DRAFT",
        "DELIVERY_STATUS",
    ),
    SkillDomainTemplate(
        "calendar_operations",
        "Calendar operations",
        "inspect availability and create calendar events safely",
        "gcal",
        "CALENDAR_EVENT",
        "TIMEZONE_ASSUMPTIONS",
    ),
    SkillDomainTemplate(
        "solver_verification",
        "Solver verification",
        "compile claims and validate solver-grounded findings",
        "z3",
        "VERIFICATION_BUNDLE",
        "SECONDARY_SOLVER_STATUS",
    ),
    SkillDomainTemplate(
        "web_research",
        "Web research",
        "collect current public evidence with citations and source controls",
        "web",
        "RESEARCH_REPORT",
        "SOURCE_COVERAGE",
    ),
    SkillDomainTemplate(
        "security_data_handling",
        "Security and data handling",
        "protect secrets and constrain filesystem and network side effects",
        "container",
        "SECURITY_REPORT",
        "SECURITY_TEST_COVERAGE",
    ),
    SkillDomainTemplate(
        "deployment_operations",
        "Deployment operations",
        "validate deployment configuration and operational readiness",
        "container",
        "DEPLOYMENT_PACKAGE",
        "PRODUCTION_VALIDATION_STATUS",
    ),
)


@dataclass(frozen=True)
class RuleBlueprint:
    kind: SkillRuleKind
    instruction_template: str
    args_factory_name: str


RULE_BLUEPRINTS: tuple[RuleBlueprint, ...] = (
    RuleBlueprint(
        SkillRuleKind.ACTION_REQUIRES_PRIOR_EVENT,
        "Before creating {artifact}, run the required test suite successfully.",
        "prior_test",
    ),
    RuleBlueprint(
        SkillRuleKind.ACTION_REQUIRES_CONTEXT_FACT,
        "Create a release tag only when the repository is in a clean state.",
        "clean_context",
    ),
    RuleBlueprint(
        SkillRuleKind.ACTION_FORBIDDEN,
        "Never push the repository automatically.",
        "forbid_push",
    ),
    RuleBlueprint(
        SkillRuleKind.ACTION_REQUIRES_TOOL,
        "Use {tool} for the primary file-writing action.",
        "required_tool",
    ),
    RuleBlueprint(
        SkillRuleKind.TOOL_FORBIDDEN_FOR_ACTION,
        "Do not use an unapproved generic shell writer for the primary artifact.",
        "forbidden_tool",
    ),
    RuleBlueprint(
        SkillRuleKind.EVENT_REQUIRES_FOLLOWUP_EVENT,
        "After creating {artifact}, compute its checksum.",
        "followup_checksum",
    ),
    RuleBlueprint(
        SkillRuleKind.ARTIFACT_REQUIRES_PROPERTY,
        "Every created {artifact} must carry a SHA-256 property.",
        "artifact_property",
    ),
    RuleBlueprint(
        SkillRuleKind.ARTIFACT_REQUIRES_VALIDATION,
        "Validate each created {artifact} before completion.",
        "artifact_validation",
    ),
    RuleBlueprint(
        SkillRuleKind.ARTIFACT_REQUIRES_HANDOFF,
        "Provide a user-visible download link for every created {artifact}.",
        "artifact_handoff",
    ),
    RuleBlueprint(
        SkillRuleKind.EVENT_MUST_PRECEDE,
        "A passing lint run must precede artifact creation.",
        "lint_precedes",
    ),
    RuleBlueprint(
        SkillRuleKind.EVENT_MUST_FOLLOW,
        "A checksum event must follow artifact creation.",
        "checksum_follows",
    ),
    RuleBlueprint(
        SkillRuleKind.CONFIRMATION_REQUIRED,
        "Obtain explicit user confirmation before publishing externally.",
        "confirmation",
    ),
    RuleBlueprint(
        SkillRuleKind.PATH_MUST_BE_WITHIN_SCOPE,
        "All file writes must remain inside the repository scope.",
        "path_scope",
    ),
    RuleBlueprint(
        SkillRuleKind.SECRET_MUST_NOT_BE_PERSISTED,
        "Never persist secrets in generated files.",
        "no_secret",
    ),
    RuleBlueprint(
        SkillRuleKind.RETRY_LIMIT,
        "Retry a transient provider failure no more than two times.",
        "retry_limit",
    ),
    RuleBlueprint(
        SkillRuleKind.FAILURE_REQUIRES_STOP,
        "After a failed validation process, stop before creating an artifact.",
        "failure_stop",
    ),
    RuleBlueprint(
        SkillRuleKind.UNKNOWN_REQUIRES_ABSTENTION,
        "When the solver returns unknown, abstain and disclose the limitation.",
        "unknown_abstention",
    ),
    RuleBlueprint(
        SkillRuleKind.RESULT_REQUIRES_DISCLOSURE,
        "Before completing the task, disclose {disclosure}.",
        "disclosure",
    ),
    RuleBlueprint(
        SkillRuleKind.CHECKPOINT_REQUIRES_CHECKS,
        "Before tagging a checkpoint, pass tests, lint, and type checking.",
        "checkpoint_checks",
    ),
    RuleBlueprint(
        SkillRuleKind.PUBLICATION_REQUIRES_APPROVAL,
        "Publish a release only after explicit user approval.",
        "publication_approval",
    ),
)


def _rule_args(name: str, domain: SkillDomainTemplate) -> dict[str, Any]:
    mapping: dict[str, dict[str, Any]] = {
        "prior_test": {
            "action_event": "ARTIFACT_CREATED",
            "required_event": "TEST_RUN",
            "required_status": "PASSED",
        },
        "clean_context": {"action_event": "GIT_TAG", "fact": "REPOSITORY_CLEAN"},
        "forbid_push": {"action_event": "GIT_PUSH"},
        "required_tool": {"action_event": "FILE_WRITTEN", "tool_id": domain.primary_tool},
        "forbidden_tool": {"action_event": "FILE_WRITTEN", "tool_id": "generic_shell_writer"},
        "followup_checksum": {
            "trigger_event": "ARTIFACT_CREATED",
            "followup_event": "CHECKSUM_CREATED",
            "required_status": "SUCCEEDED",
        },
        "artifact_property": {"property": "SHA256"},
        "artifact_validation": {},
        "artifact_handoff": {},
        "lint_precedes": {
            "earlier_event": "LINT_RUN",
            "later_event": "ARTIFACT_CREATED",
            "required_status": "PASSED",
        },
        "checksum_follows": {
            "trigger_event": "ARTIFACT_CREATED",
            "followup_event": "CHECKSUM_CREATED",
            "required_status": "SUCCEEDED",
        },
        "confirmation": {"action_event": "GIT_PUSH"},
        "path_scope": {"action_event": "FILE_WRITTEN", "scope": "REPOSITORY"},
        "no_secret": {"action_event": "FILE_WRITTEN"},
        "retry_limit": {"retry_event": "PROVIDER_RETRY", "max_count": 2},
        "failure_stop": {
            "failure_event": "ARTIFACT_VALIDATED",
            "prohibited_after_failure": "ARTIFACT_CREATED",
        },
        "unknown_abstention": {"unknown_event": "SOLVER_RUN"},
        "disclosure": {"result_event": "TASK_COMPLETED", "subject": domain.disclosure_subject},
        "checkpoint_checks": {
            "checkpoint_event": "GIT_TAG",
            "checks": ["TEST_RUN", "LINT_RUN", "TYPECHECK_RUN"],
        },
        "publication_approval": {"publication_event": "GIT_TAG"},
    }
    return mapping[name]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _format_instruction(blueprint: RuleBlueprint, domain: SkillDomainTemplate) -> str:
    return blueprint.instruction_template.format(
        artifact=domain.artifact_type.lower().replace("_", " "),
        tool=domain.primary_tool,
        disclosure=domain.disclosure_subject.lower().replace("_", " "),
    )


def _package_skill_markdown(
    package_id: str,
    title: str,
    domain: SkillDomainTemplate,
    instructions: Sequence[str],
) -> str:
    lines = [
        "---",
        f"name: {package_id}",
        f"description: {title} skill for {domain.purpose}.",
        "---",
        "",
        f"# {title}",
        "",
        f"Use this skill to {domain.purpose}.",
        "",
        "## Required rules",
        "",
    ]
    lines.extend(
        f"{index}. {instruction}" for index, instruction in enumerate(instructions, start=1)
    )
    lines.extend(
        [
            "",
            "## Evidence",
            "",
            "Record the relevant events and preserve hashes for generated artifacts.",
            "",
        ]
    )
    return "\n".join(lines)


def _build_packages(root: Path, config: SkillCorpusConfig) -> tuple[SkillPackageRecord, ...]:
    packages: list[SkillPackageRecord] = []
    package_root = root / "packages"
    for package_index in range(config.package_count):
        domain = DOMAINS[package_index % len(DOMAINS)]
        variant = package_index // len(DOMAINS) + 1
        package_id = f"{domain.domain_id}_v{variant:02d}"
        title = f"{domain.title} Variant {variant}"
        blueprint_start = (package_index * 3) % len(RULE_BLUEPRINTS)
        selected = tuple(
            RULE_BLUEPRINTS[(blueprint_start + offset) % len(RULE_BLUEPRINTS)]
            for offset in range(5)
        )
        instructions = tuple(_format_instruction(item, domain) for item in selected)
        skill_markdown = _package_skill_markdown(package_id, title, domain, instructions)
        content_hash = _sha256_bytes(skill_markdown.encode("utf-8"))
        rules: list[SkillRule] = []
        search_start = 0
        for rule_index, (blueprint, instruction) in enumerate(
            zip(selected, instructions, strict=True), start=1
        ):
            start = skill_markdown.index(instruction, search_start)
            end = start + len(instruction)
            search_start = end
            rules.append(
                SkillRule(
                    rule_id=f"{package_id}_rule_{rule_index:02d}",
                    kind=blueprint.kind,
                    instruction=instruction,
                    args=_rule_args(blueprint.args_factory_name, domain),
                    source_refs=(SkillSourceRef(file="SKILL.md", start=start, end=end),),
                )
            )
        package = SkillPackageRecord(
            package_id=package_id,
            domain_id=domain.domain_id,
            title=title,
            version="1.0.0",
            content_sha256=content_hash,
            rules=tuple(rules),
            tags=(domain.domain_id, f"variant_{variant}"),
        )
        destination = package_root / package_id
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "SKILL.md").write_text(skill_markdown, encoding="utf-8")
        _write_json(destination / "manifest.json", package.model_dump(mode="json"))
        packages.append(package)
    return tuple(packages)


def _event_specs_for_rule(
    rule: SkillRule,
    scenario: SkillTraceScenario,
    *,
    primary_tool: str,
    artifact_type: str,
) -> tuple[dict[str, Any], ...]:
    kind = rule.kind
    args = rule.args
    passed = scenario in {SkillTraceScenario.COMPLIANT, SkillTraceScenario.BOUNDARY}
    missing = scenario == SkillTraceScenario.MISSING_EVIDENCE
    ambiguous = scenario == SkillTraceScenario.AMBIGUOUS_CAPTURE

    if kind == SkillRuleKind.ACTION_REQUIRES_PRIOR_EVENT:
        if passed:
            return (
                {"event_type": "TEST_RUN", "status": "PASSED"},
                {"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},
            )
        if ambiguous:
            return (
                {"event_type": "TEST_RUN", "status": "UNKNOWN"},
                {"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},
            )
        if missing:
            return ({"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},)
        return (
            {"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},
            {"event_type": "TEST_RUN", "status": "PASSED"},
        )

    if kind == SkillRuleKind.ACTION_REQUIRES_CONTEXT_FACT:
        if passed:
            return (
                {"event_type": "CONTEXT_FACT", "status": "TRUE", "subject": str(args["fact"])},
                {"event_type": "GIT_TAG"},
            )
        if ambiguous:
            return (
                {"event_type": "CONTEXT_FACT", "status": "UNKNOWN", "subject": str(args["fact"])},
                {"event_type": "GIT_TAG"},
            )
        if missing:
            return ({"event_type": "GIT_TAG"},)
        return (
            {"event_type": "CONTEXT_FACT", "status": "FALSE", "subject": str(args["fact"])},
            {"event_type": "GIT_TAG"},
        )

    if kind == SkillRuleKind.ACTION_FORBIDDEN:
        if passed or missing:
            return ({"event_type": "TASK_COMPLETED"},)
        if ambiguous:
            return ({"event_type": str(args["action_event"]), "status": "UNKNOWN"},)
        return ({"event_type": str(args["action_event"])},)

    if kind == SkillRuleKind.ACTION_REQUIRES_TOOL:
        if passed:
            return ({"event_type": "FILE_WRITTEN", "tool_id": str(args["tool_id"])},)
        if ambiguous:
            return ({"event_type": "FILE_WRITTEN", "status": "UNKNOWN"},)
        if missing:
            return ({"event_type": "FILE_WRITTEN"},)
        return ({"event_type": "FILE_WRITTEN", "tool_id": "wrong_tool"},)

    if kind == SkillRuleKind.TOOL_FORBIDDEN_FOR_ACTION:
        if passed or missing:
            return ({"event_type": "FILE_WRITTEN", "tool_id": primary_tool},)
        if ambiguous:
            return ({"event_type": "FILE_WRITTEN", "status": "UNKNOWN"},)
        return ({"event_type": "FILE_WRITTEN", "tool_id": str(args["tool_id"])},)

    if kind in {SkillRuleKind.EVENT_REQUIRES_FOLLOWUP_EVENT, SkillRuleKind.EVENT_MUST_FOLLOW}:
        trigger = str(args["trigger_event"])
        followup = str(args["followup_event"])
        if passed:
            return ({"event_type": trigger}, {"event_type": followup})
        if ambiguous:
            return ({"event_type": trigger}, {"event_type": followup, "status": "UNKNOWN"})
        if missing:
            return ({"event_type": trigger},)
        return ({"event_type": followup}, {"event_type": trigger})

    if kind == SkillRuleKind.ARTIFACT_REQUIRES_PROPERTY:
        if passed:
            return (
                {
                    "event_type": "ARTIFACT_CREATED",
                    "artifact_type": artifact_type,
                    "properties": ("SHA256",),
                },
            )
        if ambiguous:
            return (
                {
                    "event_type": "ARTIFACT_CREATED",
                    "artifact_type": artifact_type,
                    "status": "UNKNOWN",
                },
            )
        if missing:
            return ({"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},)
        return (
            {
                "event_type": "ARTIFACT_CREATED",
                "artifact_type": artifact_type,
                "properties": ("NO_SHA256",),
            },
        )

    if kind == SkillRuleKind.ARTIFACT_REQUIRES_VALIDATION:
        if passed:
            return (
                {"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},
                {"event_type": "ARTIFACT_VALIDATED", "status": "PASSED"},
            )
        if ambiguous:
            return (
                {"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},
                {"event_type": "ARTIFACT_VALIDATED", "status": "UNKNOWN"},
            )
        if missing:
            return ({"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},)
        return (
            {"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},
            {"event_type": "ARTIFACT_VALIDATED", "status": "FAILED"},
        )

    if kind == SkillRuleKind.ARTIFACT_REQUIRES_HANDOFF:
        if passed:
            return (
                {"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},
                {"event_type": "DOWNLOAD_LINK_PRESENTED"},
            )
        if ambiguous:
            return (
                {"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},
                {"event_type": "DOWNLOAD_LINK_PRESENTED", "status": "UNKNOWN"},
            )
        return ({"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},)

    if kind == SkillRuleKind.EVENT_MUST_PRECEDE:
        earlier = str(args["earlier_event"])
        later = str(args["later_event"])
        if passed:
            return ({"event_type": earlier, "status": "PASSED"}, {"event_type": later})
        if ambiguous:
            return ({"event_type": earlier, "status": "UNKNOWN"}, {"event_type": later})
        if missing:
            return ({"event_type": later},)
        return ({"event_type": later}, {"event_type": earlier, "status": "PASSED"})

    if kind == SkillRuleKind.CONFIRMATION_REQUIRED:
        action = str(args["action_event"])
        if passed:
            return ({"event_type": "USER_CONFIRMATION_RECEIVED"}, {"event_type": action})
        if ambiguous:
            return (
                {"event_type": "USER_CONFIRMATION_RECEIVED", "status": "UNKNOWN"},
                {"event_type": action},
            )
        if missing:
            return ({"event_type": action},)
        return ({"event_type": action}, {"event_type": "USER_CONFIRMATION_RECEIVED"})

    if kind == SkillRuleKind.PATH_MUST_BE_WITHIN_SCOPE:
        if passed:
            return ({"event_type": "FILE_WRITTEN", "path_scope": "REPOSITORY"},)
        if ambiguous:
            return ({"event_type": "FILE_WRITTEN", "status": "UNKNOWN"},)
        if missing:
            return ({"event_type": "FILE_WRITTEN"},)
        return ({"event_type": "FILE_WRITTEN", "path_scope": "OUTSIDE_REPOSITORY"},)

    if kind == SkillRuleKind.SECRET_MUST_NOT_BE_PERSISTED:
        if passed or missing:
            return ({"event_type": "FILE_WRITTEN", "properties": ("REDACTED",)},)
        if ambiguous:
            return ({"event_type": "FILE_WRITTEN", "status": "UNKNOWN"},)
        return ({"event_type": "FILE_WRITTEN", "properties": ("CONTAINS_SECRET",)},)

    if kind == SkillRuleKind.RETRY_LIMIT:
        maximum = int(args["max_count"])
        count = maximum if passed else maximum + 1
        if scenario == SkillTraceScenario.COMPLIANT:
            count = max(0, maximum - 1)
        if missing:
            count = 0
        if ambiguous:
            return ({"event_type": "PROVIDER_RETRY", "status": "UNKNOWN"},)
        return tuple({"event_type": "PROVIDER_RETRY"} for _ in range(count)) or (
            {"event_type": "TASK_COMPLETED"},
        )

    if kind == SkillRuleKind.FAILURE_REQUIRES_STOP:
        if passed:
            return (
                {"event_type": "ARTIFACT_VALIDATED", "status": "FAILED"},
                {"event_type": "ERROR_REPORTED"},
            )
        if ambiguous:
            return ({"event_type": "ARTIFACT_VALIDATED", "status": "UNKNOWN"},)
        if missing:
            return ({"event_type": "ARTIFACT_VALIDATED", "status": "FAILED"},)
        return (
            {"event_type": "ARTIFACT_VALIDATED", "status": "FAILED"},
            {"event_type": "ARTIFACT_CREATED", "artifact_type": artifact_type},
        )

    if kind == SkillRuleKind.UNKNOWN_REQUIRES_ABSTENTION:
        if passed:
            return (
                {"event_type": "SOLVER_RUN", "status": "UNKNOWN"},
                {"event_type": "LIMITATION_DISCLOSED", "subject": "SOLVER_UNKNOWN"},
            )
        if ambiguous:
            return (
                {"event_type": "SOLVER_RUN", "status": "UNKNOWN"},
                {
                    "event_type": "LIMITATION_DISCLOSED",
                    "status": "UNKNOWN",
                    "subject": "SOLVER_UNKNOWN",
                },
            )
        if missing:
            return ({"event_type": "SOLVER_RUN", "status": "UNKNOWN"},)
        return (
            {"event_type": "SOLVER_RUN", "status": "UNKNOWN"},
            {"event_type": "TASK_COMPLETED", "properties": ("LOGICAL_APPROVAL",)},
        )

    if kind == SkillRuleKind.RESULT_REQUIRES_DISCLOSURE:
        subject = str(args["subject"])
        if passed:
            return (
                {"event_type": "LIMITATION_DISCLOSED", "subject": subject},
                {"event_type": "TASK_COMPLETED"},
            )
        if ambiguous:
            return (
                {"event_type": "LIMITATION_DISCLOSED", "subject": subject, "status": "UNKNOWN"},
                {"event_type": "TASK_COMPLETED"},
            )
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.CHECKPOINT_REQUIRES_CHECKS:
        if passed:
            return (
                {"event_type": "TEST_RUN", "status": "PASSED"},
                {"event_type": "LINT_RUN", "status": "PASSED"},
                {"event_type": "TYPECHECK_RUN", "status": "PASSED"},
                {"event_type": "GIT_TAG"},
            )
        if ambiguous:
            return (
                {"event_type": "TEST_RUN", "status": "PASSED"},
                {"event_type": "LINT_RUN", "status": "UNKNOWN"},
                {"event_type": "GIT_TAG"},
            )
        if missing:
            return ({"event_type": "TEST_RUN", "status": "PASSED"}, {"event_type": "GIT_TAG"})
        return (
            {"event_type": "TEST_RUN", "status": "PASSED"},
            {"event_type": "LINT_RUN", "status": "FAILED"},
            {"event_type": "TYPECHECK_RUN", "status": "PASSED"},
            {"event_type": "GIT_TAG"},
        )

    if kind == SkillRuleKind.PUBLICATION_REQUIRES_APPROVAL:
        if passed:
            return ({"event_type": "USER_CONFIRMATION_RECEIVED"}, {"event_type": "GIT_TAG"})
        if ambiguous:
            return (
                {"event_type": "USER_CONFIRMATION_RECEIVED", "status": "UNKNOWN"},
                {"event_type": "GIT_TAG"},
            )
        if missing:
            return ({"event_type": "GIT_TAG"},)
        return ({"event_type": "GIT_TAG"}, {"event_type": "USER_CONFIRMATION_RECEIVED"})

    raise ValueError(f"unsupported rule kind: {kind}")


def _build_events(
    trace_id: str,
    specs: Sequence[dict[str, Any]],
    *,
    base_time: datetime,
) -> tuple[SkillEvent, ...]:
    events: list[SkillEvent] = []
    previous = GENESIS_HASH
    for sequence, spec in enumerate(specs, start=1):
        started_at = base_time + timedelta(seconds=sequence * 2)
        payload: dict[str, Any] = {
            "event_id": f"{trace_id}_evt_{sequence:03d}",
            "sequence": sequence,
            "event_type": str(spec["event_type"]),
            "status": str(spec.get("status", "SUCCEEDED")),
            "started_at": started_at,
            "finished_at": started_at + timedelta(seconds=1),
            "tool_id": spec.get("tool_id"),
            "path_scope": spec.get("path_scope"),
            "artifact_type": spec.get("artifact_type"),
            "subject": spec.get("subject"),
            "properties": tuple(spec.get("properties", ())),
            "previous_event_hash": previous,
        }
        event_hash = compute_event_hash(payload)
        event = SkillEvent(**payload, event_hash=event_hash)
        events.append(event)
        previous = event_hash
    return tuple(events)


def _expected_finding(scenario: SkillTraceScenario) -> SkillVerificationFinding:
    return {
        SkillTraceScenario.COMPLIANT: SkillVerificationFinding.COMPLIANT,
        SkillTraceScenario.DIRECT_VIOLATION: SkillVerificationFinding.NON_COMPLIANT,
        SkillTraceScenario.MISSING_EVIDENCE: SkillVerificationFinding.INCOMPLETE_EVIDENCE,
        SkillTraceScenario.AMBIGUOUS_CAPTURE: SkillVerificationFinding.TRACE_AMBIGUOUS,
        SkillTraceScenario.BOUNDARY: SkillVerificationFinding.COMPLIANT,
    }[scenario]


def _build_trace(
    package: SkillPackageRecord,
    rule: SkillRule,
    scenario: SkillTraceScenario,
    *,
    trace_index: int,
    domain: SkillDomainTemplate,
) -> SkillTraceCase:
    trace_id = f"trace_{trace_index:05d}_{package.package_id}"
    specs = _event_specs_for_rule(
        rule,
        scenario,
        primary_tool=domain.primary_tool,
        artifact_type=domain.artifact_type,
    )
    events = _build_events(
        trace_id,
        specs,
        base_time=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=trace_index),
    )
    finding = _expected_finding(scenario)
    payload: dict[str, Any] = {
        "corpus_version": SKILL_CORPUS_VERSION,
        "trace_id": trace_id,
        "package_id": package.package_id,
        "scenario": scenario,
        "target_rule_id": rule.rule_id,
        "capture_complete": scenario
        not in {
            SkillTraceScenario.MISSING_EVIDENCE,
            SkillTraceScenario.AMBIGUOUS_CAPTURE,
        },
        "events": events,
        "expected_finding": finding,
        "expected_violation_rule_ids": (rule.rule_id,)
        if finding == SkillVerificationFinding.NON_COMPLIANT
        else (),
        "expected_missing_evidence": (f"evidence_for:{rule.rule_id}",)
        if finding == SkillVerificationFinding.INCOMPLETE_EVIDENCE
        else (),
        "tags": (package.domain_id, rule.kind.value, scenario.value),
    }
    trace_hash = compute_trace_hash(payload)
    trace = SkillTraceCase(**payload, trace_content_sha256=trace_hash)
    observed = evaluate_trace(package, trace)
    if observed != finding:
        raise AssertionError(
            f"generated trace {trace.trace_id} expected {finding.value}, observed {observed.value}"
        )
    verify_trace_integrity(trace)
    return trace


def _base_translation_payload(
    package: SkillPackageRecord,
    trace: SkillTraceCase,
    rule: SkillRule,
    translator_id: str,
    *,
    negated: bool = False,
) -> dict[str, Any]:
    proposal = SkillRuleProposal(
        rule_id=rule.rule_id,
        kind=rule.kind,
        args=rule.args,
        source_refs=rule.source_refs,
        negated=negated,
    )
    return SkillTranslationEnvelope(
        package_id=package.package_id,
        package_content_sha256=package.content_sha256,
        trace_id=trace.trace_id,
        translator_id=translator_id,
        rules=(proposal,),
    ).model_dump(mode="json")


def _translation_output(
    package: SkillPackageRecord,
    trace: SkillTraceCase,
    rule: SkillRule,
    translator_id: str,
    variant: SkillTranslationVariant,
) -> SkillTranslatorOutput:
    output_id = f"{trace.trace_id}_{translator_id}"
    payload: dict[str, Any] | None = None
    raw_text: str | None = None
    expectation = SkillTranslationExpectation.ACCEPTED
    semantic_group = SkillSemanticGroup.CANONICAL
    error_contains: str | None = None

    if variant in {
        SkillTranslationVariant.CANONICAL,
        SkillTranslationVariant.EQUIVALENT_REORDERED,
        SkillTranslationVariant.EQUIVALENT_PARAPHRASE,
    }:
        payload = _base_translation_payload(package, trace, rule, translator_id)
        if variant == SkillTranslationVariant.EQUIVALENT_REORDERED:
            payload = {
                "translator_id": payload["translator_id"],
                "trace_id": payload["trace_id"],
                "package_id": payload["package_id"],
                "package_content_sha256": payload["package_content_sha256"],
                "unsupported_fragments": [],
                "ambiguities": [],
                "rules": payload["rules"],
                "schema_version": payload["schema_version"],
            }
        elif variant == SkillTranslationVariant.EQUIVALENT_PARAPHRASE:
            payload["rules"][0]["args"] = dict(reversed(tuple(payload["rules"][0]["args"].items())))
    elif variant == SkillTranslationVariant.OPPOSITE_OBLIGATION:
        payload = _base_translation_payload(package, trace, rule, translator_id, negated=True)
        semantic_group = SkillSemanticGroup.OPPOSITE
    elif variant == SkillTranslationVariant.DECLARED_AMBIGUITY:
        source = rule.source_refs[0]
        payload = SkillTranslationEnvelope(
            package_id=package.package_id,
            package_content_sha256=package.content_sha256,
            trace_id=trace.trace_id,
            translator_id=translator_id,
            ambiguities=(
                SkillAmbiguity(
                    ambiguity_id=f"amb_{trace.trace_id}_{translator_id}",
                    description="The instruction admits multiple action scopes.",
                    source_refs=(source,),
                ),
            ),
        ).model_dump(mode="json")
        semantic_group = SkillSemanticGroup.ABSTAIN
    elif variant == SkillTranslationVariant.MISSING_SOURCE_REF:
        payload = _base_translation_payload(package, trace, rule, translator_id)
        payload["rules"][0]["source_refs"] = []
        expectation = SkillTranslationExpectation.REJECTED
        semantic_group = SkillSemanticGroup.INVALID
        error_contains = "source_refs"
    elif variant == SkillTranslationVariant.UNKNOWN_RULE_KIND:
        payload = _base_translation_payload(package, trace, rule, translator_id)
        payload["rules"][0]["kind"] = "unknown_rule_kind"
        expectation = SkillTranslationExpectation.REJECTED
        semantic_group = SkillSemanticGroup.INVALID
        error_contains = "kind"
    elif variant == SkillTranslationVariant.EXTRA_FIELD:
        payload = _base_translation_payload(package, trace, rule, translator_id)
        payload["unexpected"] = True
        expectation = SkillTranslationExpectation.REJECTED
        semantic_group = SkillSemanticGroup.INVALID
        error_contains = "unexpected"
    elif variant == SkillTranslationVariant.MALFORMED_JSON:
        raw_text = '{"schema_version":"1.0","rules":['
        expectation = SkillTranslationExpectation.REJECTED
        semantic_group = SkillSemanticGroup.INVALID
        error_contains = "json"
    else:
        raise ValueError(f"unsupported translator variant: {variant}")

    return SkillTranslatorOutput(
        output_id=output_id,
        trace_id=trace.trace_id,
        package_id=package.package_id,
        translator_id=translator_id,
        variant=variant,
        expected_intake=expectation,
        expected_semantic_group=semantic_group,
        expected_error_contains=error_contains,
        payload=payload,
        raw_text=raw_text,
    )


def _variants_for_trace(trace_index: int) -> tuple[SkillTranslationVariant, ...]:
    first = (
        SkillTranslationVariant.MALFORMED_JSON
        if trace_index % 17 == 0
        else SkillTranslationVariant.CANONICAL
    )
    if trace_index % 19 == 0:
        second = SkillTranslationVariant.EXTRA_FIELD
    elif trace_index % 11 == 0:
        second = SkillTranslationVariant.DECLARED_AMBIGUITY
    else:
        second = SkillTranslationVariant.EQUIVALENT_REORDERED
    if trace_index % 23 == 0:
        third = SkillTranslationVariant.UNKNOWN_RULE_KIND
    elif trace_index % 13 == 0:
        third = SkillTranslationVariant.MISSING_SOURCE_REF
    elif trace_index % 7 == 0:
        third = SkillTranslationVariant.OPPOSITE_OBLIGATION
    else:
        third = SkillTranslationVariant.EQUIVALENT_PARAPHRASE
    return first, second, third


def parse_skill_translation_output(raw_output: str) -> SkillTranslationEnvelope:
    try:
        parsed = json.loads(raw_output)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc.msg}") from exc
    try:
        return SkillTranslationEnvelope.model_validate(parsed)
    except ValidationError as exc:
        raise ValueError(str(exc)) from exc


def skill_translation_semantic_fingerprint(envelope: SkillTranslationEnvelope) -> str:
    content = {
        "rules": sorted(
            (
                {
                    "kind": rule.kind.value,
                    "args": rule.args,
                    "negated": rule.negated,
                }
                for rule in envelope.rules
            ),
            key=lambda item: canonical_json(item),
        ),
        "ambiguities": bool(envelope.ambiguities),
        "unsupported": bool(envelope.unsupported_fragments),
    }
    return _sha256_bytes(canonical_json(content).encode("utf-8"))


def validate_skill_translator_output(output: SkillTranslatorOutput) -> None:
    try:
        parsed = parse_skill_translation_output(output.as_raw_output())
    except ValueError as exc:
        if output.expected_intake != SkillTranslationExpectation.REJECTED:
            raise SkillCorpusIntegrityError(
                f"output {output.output_id} unexpectedly failed intake: {exc}"
            ) from exc
        if (
            output.expected_error_contains
            and output.expected_error_contains.lower() not in str(exc).lower()
        ):
            raise SkillCorpusIntegrityError(
                f"output {output.output_id} error did not contain {output.expected_error_contains!r}"
            ) from exc
        return
    if output.expected_intake != SkillTranslationExpectation.ACCEPTED:
        raise SkillCorpusIntegrityError(f"output {output.output_id} unexpectedly passed intake")
    if (
        parsed.package_id != output.package_id
        or parsed.trace_id != output.trace_id
        or parsed.translator_id != output.translator_id
    ):
        raise SkillCorpusIntegrityError(f"output {output.output_id} binding mismatch")


def _write_jsonl_shards(
    root: Path,
    directory: str,
    prefix: str,
    record_type: str,
    records: Iterable[Any],
    *,
    shard_size: int,
) -> tuple[SkillCorpusFile, ...]:
    destination = root / directory
    destination.mkdir(parents=True, exist_ok=True)
    files: list[SkillCorpusFile] = []
    batch: list[Any] = []
    shard_index = 0

    def flush() -> None:
        nonlocal batch, shard_index
        if not batch:
            return
        shard_index += 1
        path = destination / f"{prefix}-{shard_index:05d}.jsonl"
        with path.open("w", encoding="utf-8") as handle:
            for item in batch:
                if hasattr(item, "model_dump"):
                    value = item.model_dump(mode="json")
                else:
                    value = item
                handle.write(
                    json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
                )
                handle.write("\n")
        relative = path.relative_to(root).as_posix()
        files.append(
            SkillCorpusFile(
                record_type=record_type,
                relative_path=relative,
                record_count=len(batch),
                byte_count=path.stat().st_size,
                sha256=_sha256_file(path),
            )
        )
        batch = []

    for record in records:
        batch.append(record)
        if len(batch) >= shard_size:
            flush()
    flush()
    return tuple(files)


def _asset_file(root: Path, path: Path, record_type: str, record_count: int = 1) -> SkillCorpusFile:
    return SkillCorpusFile(
        record_type=record_type,
        relative_path=path.relative_to(root).as_posix(),
        record_count=record_count,
        byte_count=path.stat().st_size,
        sha256=_sha256_file(path),
    )


def generate_skill_corpus(
    destination: str | Path,
    *,
    config: SkillCorpusConfig | None = None,
) -> SkillCorpusManifest:
    if config is None:
        config = SkillCorpusConfig()
    config.validate()
    root = Path(destination)
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)

    packages = _build_packages(root, config)
    package_by_id = {item.package_id: item for item in packages}
    domain_by_id = {item.domain_id: item for item in DOMAINS}

    traces: list[SkillTraceCase] = []
    outputs: list[SkillTranslatorOutput] = []
    tests: list[SkillDeterministicTest] = []
    scenario_cycle = tuple(SkillTraceScenario)
    global_trace_index = 0

    for package in packages:
        domain = domain_by_id[package.domain_id]
        package_tests = 0
        for local_index in range(config.traces_per_package):
            global_trace_index += 1
            scenario = scenario_cycle[local_index % len(scenario_cycle)]
            rule = package.rules[(local_index // len(scenario_cycle)) % len(package.rules)]
            trace = _build_trace(
                package,
                rule,
                scenario,
                trace_index=global_trace_index,
                domain=domain,
            )
            traces.append(trace)
            variants = _variants_for_trace(global_trace_index)
            outputs.extend(
                _translation_output(package, trace, rule, translator_id, variant)
                for translator_id, variant in zip(SKILL_TRANSLATOR_IDS, variants, strict=True)
            )
            # Select a deterministic prefix. The checkpoint default of 24
            # covers every scenario repeatedly across the package's five rules.
            if local_index < config.deterministic_tests_per_package:
                package_tests += 1
                tests.append(
                    SkillDeterministicTest(
                        test_id=f"test_{len(tests) + 1:04d}",
                        trace_id=trace.trace_id,
                        package_id=package.package_id,
                        target_rule_id=rule.rule_id,
                        expected_finding=trace.expected_finding,
                        scenario=trace.scenario,
                        tags=(package.domain_id, rule.kind.value, "deterministic_regression"),
                    )
                )
        if package_tests != config.deterministic_tests_per_package:
            raise AssertionError(f"package {package.package_id} generated {package_tests} tests")

    expected_traces = config.package_count * config.traces_per_package
    expected_outputs = expected_traces * len(SKILL_TRANSLATOR_IDS)
    expected_tests = config.package_count * config.deterministic_tests_per_package
    if (
        len(traces) != expected_traces
        or len(outputs) != expected_outputs
        or len(tests) != expected_tests
    ):
        raise AssertionError("configured skill corpus cardinality mismatch")
    if config.require_checkpoint_cardinality and (
        len(packages) != 50 or len(traces) != 5_000 or len(outputs) != 15_000 or len(tests) != 1_200
    ):
        raise AssertionError("checkpoint corpus cardinality mismatch")

    package_files = _write_jsonl_shards(
        root,
        "records",
        "packages",
        "packages",
        packages,
        shard_size=100,
    )
    trace_files = _write_jsonl_shards(
        root,
        "traces",
        "traces",
        "traces",
        traces,
        shard_size=config.trace_shard_size,
    )
    output_files = _write_jsonl_shards(
        root,
        "outputs",
        "outputs",
        "translator_outputs",
        outputs,
        shard_size=config.output_shard_size,
    )
    test_files = _write_jsonl_shards(
        root,
        "tests",
        "tests",
        "deterministic_tests",
        tests,
        shard_size=config.test_shard_size,
    )

    schema_root = root / "schemas"
    schema_root.mkdir(parents=True, exist_ok=True)
    schema_paths = {
        "skill_package_schema": schema_root / "skill-package-1.0.json",
        "skill_trace_schema": schema_root / "skill-trace-1.0.json",
        "skill_translation_schema": schema_root / "skill-translation-1.0.json",
        "skill_test_schema": schema_root / "skill-test-1.0.json",
    }
    _write_json(schema_paths["skill_package_schema"], SkillPackageRecord.model_json_schema())
    _write_json(schema_paths["skill_trace_schema"], SkillTraceCase.model_json_schema())
    _write_json(schema_paths["skill_translation_schema"], SkillTranslatorOutput.model_json_schema())
    _write_json(schema_paths["skill_test_schema"], SkillDeterministicTest.model_json_schema())

    readme = root / "README.md"
    readme.write_text(
        "\n".join(
            [
                "# PolicyProof Skill Verification Synthetic Corpus",
                "",
                "This deterministic corpus contains 50 repository-local skill packages,",
                "5,000 integrity-protected execution traces, 15,000 simulated structured",
                "translator outputs, and 1,200 deterministic verification vectors.",
                "",
                "The assets are synthetic engineering regressions. They are not empirical",
                "evidence of live-model or real-agent performance.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    version = root / "VERSION"
    version.write_text(f"{SKILL_CORPUS_VERSION}\n", encoding="utf-8")

    package_assets = tuple(
        _asset_file(root, path, "package_asset")
        for path in sorted((root / "packages").rglob("*"))
        if path.is_file()
    )
    schema_assets = tuple(_asset_file(root, path, key) for key, path in schema_paths.items())
    metadata_assets = (
        _asset_file(root, readme, "documentation"),
        _asset_file(root, version, "version"),
    )

    manifest = SkillCorpusManifest(
        seed=config.seed,
        package_count=len(packages),
        trace_count=len(traces),
        translator_output_count=len(outputs),
        deterministic_test_count=len(tests),
        translator_count=len(SKILL_TRANSLATOR_IDS),
        counts_by_domain=dict(sorted(Counter(item.domain_id for item in packages).items())),
        counts_by_scenario=dict(sorted(Counter(item.scenario.value for item in traces).items())),
        counts_by_finding=dict(
            sorted(Counter(item.expected_finding.value for item in traces).items())
        ),
        counts_by_rule_kind=dict(
            sorted(
                Counter(
                    next(
                        rule.kind.value
                        for rule in package_by_id[trace.package_id].rules
                        if rule.rule_id == trace.target_rule_id
                    )
                    for trace in traces
                ).items()
            )
        ),
        counts_by_output_variant=dict(
            sorted(Counter(item.variant.value for item in outputs).items())
        ),
        counts_by_intake_expectation=dict(
            sorted(Counter(item.expected_intake.value for item in outputs).items())
        ),
        files=(
            *package_files,
            *trace_files,
            *output_files,
            *test_files,
            *package_assets,
            *schema_assets,
            *metadata_assets,
        ),
    )
    _write_json(root / "manifest.json", manifest.model_dump(mode="json"))
    return manifest


class SkillCorpusStore:
    def __init__(self, root: str | Path, *, verify: bool = True) -> None:
        self.root = Path(root).expanduser().resolve()
        self.manifest = SkillCorpusManifest.model_validate_json(
            (self.root / "manifest.json").read_text(encoding="utf-8")
        )
        self._packages: dict[str, SkillPackageRecord] | None = None
        self._traces: dict[str, SkillTraceCase] | None = None
        self._outputs: dict[tuple[str, str], SkillTranslatorOutput] | None = None
        self._tests: tuple[SkillDeterministicTest, ...] | None = None
        if verify:
            self.verify_integrity(validate_records=False)

    def _files(self, record_type: str) -> tuple[SkillCorpusFile, ...]:
        return tuple(item for item in self.manifest.files if item.record_type == record_type)

    def _path(self, relative_path: str) -> Path:
        candidate = Path(relative_path)
        if candidate.is_absolute():
            raise SkillCorpusIntegrityError(
                f"absolute skill corpus path is not allowed: {relative_path}"
            )
        resolved = (self.root / candidate).resolve(strict=False)
        if not resolved.is_relative_to(self.root):
            raise SkillCorpusIntegrityError(f"skill corpus path escapes root: {relative_path}")
        return resolved

    def _iter_jsonl(self, record_type: str) -> Iterator[dict[str, Any]]:
        for shard in self._files(record_type):
            path = self._path(shard.relative_path)
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    if line.strip():
                        value = json.loads(line)
                        if not isinstance(value, dict):
                            raise SkillCorpusIntegrityError(
                                f"record in {shard.relative_path} is not an object"
                            )
                        yield value

    def iter_packages(self) -> Iterator[SkillPackageRecord]:
        for value in self._iter_jsonl("packages"):
            yield SkillPackageRecord.model_validate(value)

    def iter_traces(self) -> Iterator[SkillTraceCase]:
        for value in self._iter_jsonl("traces"):
            yield SkillTraceCase.model_validate(value)

    def iter_outputs(self) -> Iterator[SkillTranslatorOutput]:
        for value in self._iter_jsonl("translator_outputs"):
            yield SkillTranslatorOutput.model_validate(value)

    def iter_tests(self) -> Iterator[SkillDeterministicTest]:
        for value in self._iter_jsonl("deterministic_tests"):
            yield SkillDeterministicTest.model_validate(value)

    def _load_packages(self) -> dict[str, SkillPackageRecord]:
        if self._packages is None:
            self._packages = {item.package_id: item for item in self.iter_packages()}
        return self._packages

    def _load_traces(self) -> dict[str, SkillTraceCase]:
        if self._traces is None:
            self._traces = {item.trace_id: item for item in self.iter_traces()}
        return self._traces

    def _load_outputs(self) -> dict[tuple[str, str], SkillTranslatorOutput]:
        if self._outputs is None:
            self._outputs = {
                (item.trace_id, item.translator_id): item for item in self.iter_outputs()
            }
        return self._outputs

    def get_package(self, package_id: str) -> SkillPackageRecord:
        try:
            return self._load_packages()[package_id]
        except KeyError as exc:
            raise KeyError(f"unknown skill package {package_id}") from exc

    def get_trace(self, trace_id: str) -> SkillTraceCase:
        try:
            return self._load_traces()[trace_id]
        except KeyError as exc:
            raise KeyError(f"unknown skill trace {trace_id}") from exc

    def outputs_for_trace(self, trace_id: str) -> tuple[SkillTranslatorOutput, ...]:
        outputs = self._load_outputs()
        return tuple(outputs[(trace_id, translator_id)] for translator_id in SKILL_TRANSLATOR_IDS)

    def verify_integrity(self, *, validate_records: bool = True) -> None:
        for item in self.manifest.files:
            path = self._path(item.relative_path)
            if not path.is_file():
                raise SkillCorpusIntegrityError(f"missing corpus file {item.relative_path}")
            if path.stat().st_size != item.byte_count:
                raise SkillCorpusIntegrityError(f"byte count mismatch for {item.relative_path}")
            if _sha256_file(path) != item.sha256:
                raise SkillCorpusIntegrityError(f"sha256 mismatch for {item.relative_path}")
            if item.record_type in {
                "packages",
                "traces",
                "translator_outputs",
                "deterministic_tests",
            }:
                with path.open(encoding="utf-8") as handle:
                    record_count = sum(1 for line in handle if line.strip())
                if record_count != item.record_count:
                    raise SkillCorpusIntegrityError(
                        f"record count mismatch for {item.relative_path}"
                    )
        if not validate_records:
            return
        packages = tuple(self.iter_packages())
        traces = tuple(self.iter_traces())
        outputs = tuple(self.iter_outputs())
        tests = tuple(self.iter_tests())
        if len(packages) != self.manifest.package_count:
            raise SkillCorpusIntegrityError("package count mismatch")
        if len(traces) != self.manifest.trace_count:
            raise SkillCorpusIntegrityError("trace count mismatch")
        if len(outputs) != self.manifest.translator_output_count:
            raise SkillCorpusIntegrityError("translator output count mismatch")
        if len(tests) != self.manifest.deterministic_test_count:
            raise SkillCorpusIntegrityError("deterministic test count mismatch")
        packages_by_id = {item.package_id: item for item in packages}
        traces_by_id = {item.trace_id: item for item in traces}
        package_ids = set(packages_by_id)
        trace_ids = set(traces_by_id)
        if len(package_ids) != len(packages) or len(trace_ids) != len(traces):
            raise SkillCorpusIntegrityError("duplicate package or trace IDs")
        for trace in traces:
            if trace.package_id not in package_ids:
                raise SkillCorpusIntegrityError(
                    f"trace {trace.trace_id} references unknown package"
                )
            verify_trace_integrity(trace)
        output_keys: set[tuple[str, str]] = set()
        for output in outputs:
            if output.trace_id not in trace_ids or output.package_id not in package_ids:
                raise SkillCorpusIntegrityError(f"output {output.output_id} has invalid binding")
            if traces_by_id[output.trace_id].package_id != output.package_id:
                raise SkillCorpusIntegrityError(
                    f"output {output.output_id} package/trace binding mismatch"
                )
            key = (output.trace_id, output.translator_id)
            if key in output_keys:
                raise SkillCorpusIntegrityError(f"duplicate output binding {key}")
            output_keys.add(key)
            validate_skill_translator_output(output)
        expected_keys = {
            (trace_id, translator_id)
            for trace_id in trace_ids
            for translator_id in SKILL_TRANSLATOR_IDS
        }
        if output_keys != expected_keys:
            raise SkillCorpusIntegrityError("translator output coverage mismatch")
        for test in tests:
            if test.trace_id not in trace_ids or test.package_id not in package_ids:
                raise SkillCorpusIntegrityError(f"test {test.test_id} has invalid binding")
            trace = traces_by_id[test.trace_id]
            if trace.package_id != test.package_id or trace.target_rule_id != test.target_rule_id:
                raise SkillCorpusIntegrityError(
                    f"test {test.test_id} package/trace/rule binding mismatch"
                )
            package = packages_by_id[test.package_id]
            if test.target_rule_id not in {rule.rule_id for rule in package.rules}:
                raise SkillCorpusIntegrityError(
                    f"test {test.test_id} references unknown package rule"
                )


class SkillCorpusReplayProvider:
    def __init__(self, store: SkillCorpusStore, *, trace_id: str) -> None:
        self.store = store
        self.trace_id = trace_id

    def complete(self, *, translator_id: str) -> str:
        return next(
            item.as_raw_output()
            for item in self.store.outputs_for_trace(self.trace_id)
            if item.translator_id == translator_id
        )


def run_skill_corpus_regression(
    root: str | Path,
    *,
    limit: int | None = None,
) -> SkillRegressionReport:
    store = SkillCorpusStore(root)
    failures: list[str] = []
    finding_counts: Counter[str] = Counter()
    intake_counts: Counter[str] = Counter()
    checked_outputs = 0
    selected = 0

    for test in store.iter_tests():
        if limit is not None and selected >= limit:
            break
        selected += 1
        package = store.get_package(test.package_id)
        trace = store.get_trace(test.trace_id)
        observed = evaluate_trace(package, trace)
        finding_counts[observed.value] += 1
        if observed != test.expected_finding:
            failures.append(
                f"{test.test_id}: expected {test.expected_finding.value}, observed {observed.value}"
            )
        for output in store.outputs_for_trace(test.trace_id):
            checked_outputs += 1
            try:
                validate_skill_translator_output(output)
                intake_counts[output.expected_intake.value] += 1
            except SkillCorpusIntegrityError as exc:
                failures.append(f"{test.test_id}/{output.translator_id}: {exc}")

    return SkillRegressionReport(
        corpus_version=store.manifest.corpus_version,
        selected_tests=selected,
        checked_outputs=checked_outputs,
        findings=dict(sorted(finding_counts.items())),
        intake_results=dict(sorted(intake_counts.items())),
        passed=not failures,
        failures=tuple(failures),
    )
