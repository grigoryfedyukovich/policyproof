"""Launches the PolicyProof FastAPI app for Playwright E2E tests.

Two modes, chosen by env var, since the two pages need different setups:

- Default (POLICYPROOF_E2E_AUTH_REQUIRED unset): auth disabled, matching the
  audit plan's "Playwright against a temporary SQLite database" scope. Seeds
  an in-memory database and a synthetic annotation project up front, since
  `annotate.html` consumes a project that already exists -- there is no
  browser workflow for creating one.
- POLICYPROOF_E2E_AUTH_REQUIRED=1: auth enabled with no valid token issuance
  wired up for the browser, used only by the token-rejection test -- with
  auth disabled, the app accepts any (or no) bearer token, so that path can
  only be exercised against a real auth-required instance.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import uvicorn  # noqa: E402
from app.evaluation.corpus import SyntheticCorpusConfig, generate_corpus  # noqa: E402
from app.evaluation.governance import generate_fixture_benchmark_package  # noqa: E402
from app.main import create_app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

PORT = int(os.getenv("POLICYPROOF_E2E_PORT", "8931"))
AUTH_REQUIRED = os.getenv("POLICYPROOF_E2E_AUTH_REQUIRED", "0") == "1"
SEED_OUTPUT_PATH = Path(__file__).resolve().parent / ".seed.json"


def _seed_annotation_project(app, evaluation_root: Path) -> str:
    corpus = evaluation_root / "corpus"
    benchmark = evaluation_root / "benchmark"
    generate_corpus(
        corpus,
        config=SyntheticCorpusConfig(
            seed=83,
            shard_size=13,
            single_per_finding_per_domain=1,
            multi_per_domain=1,
            ambiguous_per_domain=1,
            unsupported_per_domain=1,
            adversarial_per_domain=1,
        ),
    )
    generate_fixture_benchmark_package(corpus, benchmark, case_count=8, seed=89)
    # Not used as a context manager: app.state.repository is already set at
    # construction time (see create_app), and entering/exiting TestClient as
    # a context manager would fire the app's lifespan shutdown, closing the
    # same in-memory SQLite connection that uvicorn.run() reuses afterward.
    client = TestClient(app)
    response = client.post(
        "/api/evaluations/annotation-projects",
        json={
            "name": "e2e-annotation-project",
            "benchmark_root": "benchmark",
            "corpus_root": "corpus",
            "required_annotations_per_case": 2,
        },
    )
    response.raise_for_status()
    project_id = response.json()["project_id"]
    activate = client.post(
        f"/api/evaluations/annotation-projects/{project_id}/status",
        json={"status": "ACTIVE"},
    )
    activate.raise_for_status()
    return project_id


def main() -> None:
    evaluation_root = Path(tempfile.mkdtemp(prefix="policyproof-e2e-"))
    app = create_app(
        db_path=":memory:",
        auth_required=AUTH_REQUIRED,
        auth_secret="e2e-test-secret-not-for-production" if AUTH_REQUIRED else None,
        evaluation_root=evaluation_root,
    )
    if not AUTH_REQUIRED:
        project_id = _seed_annotation_project(app, evaluation_root)
        SEED_OUTPUT_PATH.write_text(
            json.dumps({"annotation_project_id": project_id}), encoding="utf-8"
        )
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
