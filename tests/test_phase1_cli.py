from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from app import cli
from app.evaluation.annotation_ops import AnnotationProjectStatus
from app.evaluation.governance import BenchmarkSplit
from app.security.auth import Role


@dataclass(frozen=True)
class CliDispatchCase:
    name: str
    argv: tuple[str, ...]
    target: str
    expected_args: tuple[Any, ...] = ()
    expected_kwargs: tuple[tuple[str, Any], ...] = ()

    @property
    def kwargs(self) -> dict[str, Any]:
        return dict(self.expected_kwargs)


CLI_CASES = (
    CliDispatchCase("demo", ("demo",), "demo"),
    CliDispatchCase("assurance", ("assurance-demo",), "assurance_demo"),
    CliDispatchCase("refinement", ("refinement-demo",), "refinement_demo"),
    CliDispatchCase("document", ("document-demo",), "document_demo"),
    CliDispatchCase("certification", ("certification-demo",), "certification_demo"),
    CliDispatchCase(
        "retrieval",
        ("retrieval-certification-demo",),
        "retrieval_certification_demo",
    ),
    CliDispatchCase("llm_status", ("llm-status",), "llm_status_cli"),
    CliDispatchCase(
        "llm_translate",
        ("llm-translate", "policy.json", "a request", "--translator-count", "4"),
        "llm_translate_cli",
        ("policy.json", "a request"),
        (("translator_count", 4),),
    ),
    CliDispatchCase(
        "llm_verify",
        (
            "llm-verify",
            "policy.json",
            "a request",
            "--translator-count",
            "5",
            "--required-agreement",
            "3",
            "--timeout-ms",
            "1250",
        ),
        "llm_verify_cli",
        ("policy.json", "a request"),
        (("translator_count", 5), ("required_agreement", 3), ("timeout_ms", 1250)),
    ),
    CliDispatchCase("init_db", ("init-db", "db.sqlite"), "init_db", ("db.sqlite",)),
    CliDispatchCase(
        "bootstrap",
        (
            "bootstrap-tenant",
            "db.sqlite",
            "--tenant-id",
            "tenant-a",
            "--tenant-name",
            "Tenant A",
            "--user-id",
            "alice",
            "--email",
            "alice@example.test",
            "--roles",
            "editor, reviewer",
        ),
        "bootstrap_tenant",
        ("db.sqlite",),
        (
            ("tenant_id", "tenant-a"),
            ("tenant_name", "Tenant A"),
            ("user_id", "alice"),
            ("email", "alice@example.test"),
            ("roles", (Role.EDITOR, Role.REVIEWER)),
        ),
    ),
    CliDispatchCase(
        "issue_token",
        (
            "issue-token",
            "db.sqlite",
            "--tenant-id",
            "tenant-a",
            "--user-id",
            "alice",
            "--secret",
            "s" * 32,
            "--issuer",
            "tests",
            "--ttl-seconds",
            "7200",
        ),
        "issue_token",
        ("db.sqlite",),
        (
            ("tenant_id", "tenant-a"),
            ("user_id", "alice"),
            ("secret", "s" * 32),
            ("issuer", "tests"),
            ("ttl_seconds", 7200),
        ),
    ),
    CliDispatchCase(
        "generate_corpus",
        (
            "generate-corpus",
            "corpus",
            "--seed",
            "7",
            "--shard-size",
            "25",
            "--overwrite",
        ),
        "generate_local_corpus",
        ("corpus",),
        (("seed", 7), ("shard_size", 25), ("overwrite", True)),
    ),
    CliDispatchCase(
        "verify_corpus",
        ("verify-corpus", "corpus", "--hashes-only"),
        "verify_local_corpus",
        ("corpus",),
        (("validate_records", False),),
    ),
    CliDispatchCase(
        "run_corpus",
        ("run-corpus-regression", "corpus", "--limit", "12", "--timeout-ms", "500"),
        "run_local_corpus_regression",
        ("corpus",),
        (("limit", 12), ("timeout_ms", 500)),
    ),
    CliDispatchCase(
        "generate_skill_corpus",
        ("generate-skill-corpus", "skills"),
        "generate_skill_corpus_cli",
        ("skills",),
    ),
    CliDispatchCase(
        "verify_skill_corpus",
        ("verify-skill-corpus", "skills", "--hashes-only"),
        "verify_skill_corpus_cli",
        ("skills",),
        (("validate_records", False),),
    ),
    CliDispatchCase(
        "run_skill_corpus",
        ("run-skill-corpus-regression", "skills", "--limit", "42"),
        "run_skill_corpus_regression_cli",
        ("skills",),
        (("limit", 42),),
    ),
    CliDispatchCase(
        "generate_pilot",
        (
            "generate-pilot-benchmark",
            "corpus",
            "pilot.json",
            "--single-per-domain-finding",
            "4",
            "--multi-per-domain",
            "5",
            "--overwrite",
        ),
        "generate_local_pilot",
        ("corpus", "pilot.json"),
        (
            ("single_per_domain_finding", 4),
            ("multi_per_domain", 5),
            ("overwrite", True),
        ),
    ),
    CliDispatchCase(
        "run_pilot",
        (
            "run-pilot-benchmark",
            "corpus",
            "pilot.json",
            "--limit",
            "8",
            "--timeout-ms",
            "750",
            "--high-assurance",
        ),
        "run_local_pilot",
        ("corpus", "pilot.json"),
        (("limit", 8), ("timeout_ms", 750), ("high_assurance", True)),
    ),
    CliDispatchCase(
        "generate_benchmark",
        (
            "generate-benchmark-fixture",
            "corpus",
            "benchmark",
            "--case-count",
            "20",
            "--seed",
            "9",
            "--overwrite",
        ),
        "generate_benchmark_fixture",
        ("corpus", "benchmark"),
        (("case_count", 20), ("seed", 9), ("overwrite", True)),
    ),
    CliDispatchCase(
        "verify_benchmark",
        (
            "verify-benchmark-package",
            "benchmark",
            "--corpus-root",
            "corpus",
            "--leakage-threshold",
            "0.8",
        ),
        "verify_benchmark_package",
        ("benchmark",),
        (("corpus_root", "corpus"), ("leakage_threshold", 0.8)),
    ),
    CliDispatchCase(
        "live_replay",
        (
            "run-live-certification-replay",
            "corpus",
            "benchmark",
            "--run-id",
            "run-1",
            "--split",
            "VALIDATION",
            "--limit",
            "3",
            "--repetitions",
            "2",
            "--timeout-ms",
            "400",
            "--output",
            "run.json",
        ),
        "run_live_certification_replay",
        ("corpus", "benchmark"),
        (
            ("run_id", "run-1"),
            ("split", BenchmarkSplit.VALIDATION),
            ("limit", 3),
            ("repetitions", 2),
            ("timeout_ms", 400),
            ("output_path", "run.json"),
        ),
    ),
    CliDispatchCase(
        "create_annotation",
        (
            "create-annotation-project",
            "db.sqlite",
            "benchmark",
            "corpus",
            "--name",
            "Review",
            "--created-by",
            "alice",
            "--required-annotations",
            "3",
            "--activate",
        ),
        "create_annotation_project_cli",
        ("db.sqlite", "benchmark", "corpus"),
        (
            ("name", "Review"),
            ("created_by", "alice"),
            ("required_annotations", 3),
            ("activate", True),
        ),
    ),
    CliDispatchCase(
        "annotation_status",
        (
            "set-annotation-project-status",
            "db.sqlite",
            "project-1",
            "FROZEN",
            "--actor",
            "alice",
        ),
        "set_annotation_project_status_cli",
        ("db.sqlite", "project-1"),
        (("status", AnnotationProjectStatus.FROZEN), ("actor", "alice")),
    ),
    CliDispatchCase(
        "annotation_export",
        (
            "export-annotation-project",
            "db.sqlite",
            "project-1",
            "export",
            "--overwrite",
        ),
        "export_annotation_project_cli",
        ("db.sqlite", "project-1", "export"),
        (("overwrite", True),),
    ),
    CliDispatchCase(
        "compare_runs",
        ("compare-certification-runs", "base.json", "candidate.json", "--output", "diff.json"),
        "compare_certification_runs_cli",
        ("base.json", "candidate.json"),
        (("output_path", "diff.json"),),
    ),
    CliDispatchCase(
        "sign_attestation",
        (
            "sign-release-attestation",
            "cert.json",
            "--project-id",
            "project-1",
            "--benchmark-hash",
            "a" * 64,
            "--issued-by",
            "alice",
            "--claim",
            "soundness",
            "--claim",
            "stability",
            "--secret-env",
            "ATTEST_SECRET",
            "--output",
            "attestation.json",
        ),
        "sign_release_attestation_cli",
        ("cert.json",),
        (
            ("project_id", "project-1"),
            ("benchmark_hash", "a" * 64),
            ("issued_by", "alice"),
            ("claims", ("soundness", "stability")),
            ("secret_env", "ATTEST_SECRET"),
            ("output_path", "attestation.json"),
        ),
    ),
    CliDispatchCase(
        "verify_attestation",
        ("verify-release-attestation", "attestation.json", "--secret-env", "ATTEST_SECRET"),
        "verify_release_attestation_cli",
        ("attestation.json",),
        (("secret_env", "ATTEST_SECRET"),),
    ),
)


EXPECTED_COMMANDS = {
    "demo",
    "assurance-demo",
    "refinement-demo",
    "document-demo",
    "certification-demo",
    "retrieval-certification-demo",
    "llm-status",
    "llm-translate",
    "llm-verify",
    "init-db",
    "bootstrap-tenant",
    "issue-token",
    "generate-corpus",
    "verify-corpus",
    "run-corpus-regression",
    "generate-skill-corpus",
    "verify-skill-corpus",
    "run-skill-corpus-regression",
    "generate-pilot-benchmark",
    "run-pilot-benchmark",
    "generate-benchmark-fixture",
    "verify-benchmark-package",
    "run-live-certification-replay",
    "create-annotation-project",
    "set-annotation-project-status",
    "export-annotation-project",
    "compare-certification-runs",
    "sign-release-attestation",
    "verify-release-attestation",
}


def test_build_parser_registers_every_supported_command() -> None:
    parser = cli.build_parser()
    subparser_action = next(
        action
        for action in parser._actions
        if action.dest == "command"  # noqa: SLF001
    )
    assert set(subparser_action.choices) == EXPECTED_COMMANDS


@pytest.mark.parametrize("case", CLI_CASES, ids=lambda case: case.name)
def test_main_parses_and_dispatches_each_command(
    case: CliDispatchCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def record(*args: Any, **kwargs: Any) -> None:
        calls.append((args, kwargs))

    monkeypatch.setattr(cli, case.target, record)
    cli.main(case.argv)
    assert calls == [(case.expected_args, case.kwargs)]


@pytest.mark.parametrize(
    "argv",
    [
        (),
        ("unknown-command",),
        ("llm-translate", "policy.json", "text", "--translator-count", "0"),
        ("llm-verify", "policy.json", "text", "--translator-count", "11"),
        ("set-annotation-project-status", "db", "project", "NOT_A_STATUS", "--actor", "a"),
        ("run-live-certification-replay", "corpus", "benchmark", "--split", "UNKNOWN"),
    ],
)
def test_main_rejects_invalid_cli_arguments(argv: tuple[str, ...]) -> None:
    with pytest.raises(SystemExit) as raised:
        cli.main(argv)
    assert raised.value.code == 2


def test_init_db_creates_parent_and_closes_repository(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    events: list[object] = []

    class Repository:
        def close(self) -> None:
            events.append("closed")

    def create_repository(location: str) -> Repository:
        events.append(location)
        return Repository()

    monkeypatch.setattr(cli, "create_repository", create_repository)
    destination = tmp_path / "nested" / "policyproof.db"
    cli.init_db(str(destination))
    assert destination.parent.is_dir()
    assert events == [str(destination), "closed"]
    assert str(destination) in capsys.readouterr().out


def test_init_db_does_not_treat_postgres_url_as_a_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    locations: list[str] = []

    class Repository:
        def close(self) -> None:
            pass

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        cli,
        "create_repository",
        lambda location: locations.append(location) or Repository(),
    )
    cli.init_db("postgresql://db.example/policyproof")
    assert locations == ["postgresql://db.example/policyproof"]
    assert not (tmp_path / "postgresql:").exists()


def test_bootstrap_tenant_closes_repository_when_storage_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class Repository:
        def create_tenant(self, *args: Any, **kwargs: Any) -> None:
            del args, kwargs
            events.append("create")
            raise RuntimeError("storage failed")

        def close(self) -> None:
            events.append("close")

    monkeypatch.setattr(cli, "create_repository", lambda _: Repository())
    with pytest.raises(RuntimeError, match="storage failed"):
        cli.bootstrap_tenant(
            "db",
            tenant_id="tenant",
            tenant_name="Tenant",
            user_id="user",
            email=None,
            roles=(Role.ADMIN,),
        )
    assert events == ["create", "close"]


def test_issue_token_rejects_missing_membership_and_closes_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class Repository:
        def get_tenant_membership(self, **kwargs: Any) -> None:
            del kwargs
            return None

        def close(self) -> None:
            events.append("close")

    monkeypatch.setattr(cli, "create_repository", lambda _: Repository())
    with pytest.raises(SystemExit, match="active tenant membership not found"):
        cli.issue_token(
            "db",
            tenant_id="tenant",
            user_id="user",
            secret="s" * 32,
            issuer="tests",
            ttl_seconds=3600,
        )
    assert events == ["close"]


@pytest.mark.parametrize(
    ("function_name", "report_attribute"),
    [
        ("run_local_corpus_regression", "passed"),
        ("run_local_pilot", "release_gate_passed"),
        ("run_live_certification_replay", "passed"),
    ],
)
def test_cli_gate_functions_exit_nonzero_on_failed_report(
    function_name: str,
    report_attribute: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class Report:
        def model_dump_json(self, *, indent: int) -> str:
            assert indent == 2
            return "{}"

    report = Report()
    setattr(report, report_attribute, False)
    target = getattr(cli, function_name)

    if function_name == "run_local_corpus_regression":
        monkeypatch.setattr(cli, "run_corpus_regression", lambda *args, **kwargs: report)
        args = (str(tmp_path),)
        kwargs = {"limit": 1, "timeout_ms": 100}
    elif function_name == "run_local_pilot":
        monkeypatch.setattr(cli, "run_pilot_benchmark", lambda *args, **kwargs: report)
        args = (str(tmp_path), str(tmp_path / "pilot.json"))
        kwargs = {"limit": 1, "timeout_ms": 100, "high_assurance": False}
    else:
        monkeypatch.setattr(
            cli,
            "run_corpus_live_certification_replay",
            lambda *args, **kwargs: report,
        )
        args = (str(tmp_path), str(tmp_path))
        kwargs = {
            "run_id": "run",
            "split": BenchmarkSplit.TEST,
            "limit": 1,
            "repetitions": 1,
            "timeout_ms": 100,
            "output_path": None,
        }

    with pytest.raises(SystemExit) as raised:
        target(*args, **kwargs)
    assert raised.value.code == 1


@pytest.mark.parametrize(
    "function_name",
    ["sign_release_attestation_cli", "verify_release_attestation_cli"],
)
def test_attestation_commands_require_server_side_secret(
    function_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MISSING_ATTESTATION_SECRET", raising=False)
    function = getattr(cli, function_name)
    with pytest.raises(SystemExit, match="environment variable MISSING_ATTESTATION_SECRET"):
        if function_name == "sign_release_attestation_cli":
            function(
                "certification.json",
                project_id="project",
                benchmark_hash="a" * 64,
                issued_by="alice",
                claims=("claim",),
                secret_env="MISSING_ATTESTATION_SECRET",
                output_path="attestation.json",
            )
        else:
            function("attestation.json", secret_env="MISSING_ATTESTATION_SECRET")
