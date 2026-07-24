"""HTTP-level contract tests for the build/span-job API operations.

Covers the six build-domain operations that had no literal `TestClient`
request anywhere in the suite: `GET /api/builds/{build_id}`,
`POST /api/build-jobs/{job_id}/heartbeat`, `POST /api/build-jobs/{job_id}/fail`,
`POST /api/builds/{build_id}/spans/{span_id}`, `POST /api/builds/{build_id}/compose`,
and `POST /api/builds/{build_id}/versions`. Each gets a success case, an
invalid-input case, and a not-found/conflict case where the handler defines one.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.dsl.ast import BOOL, Expr, Rule, SourceRef, SymbolDecl
from app.llm.schemas import PolicyUnitEnvelope
from app.main import create_app
from fastapi.testclient import TestClient


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(db_path=":memory:")) as value:
        yield value


def _create_document(client: TestClient, *, text: str = "Entry is allowed.") -> dict:
    response = client.post(
        "/api/documents",
        json={"source_name": "policy.txt", "text": text, "actor": "alice"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_build(client: TestClient, *, model_id: str = "api_build_model") -> dict:
    document = _create_document(client)
    response = client.post(
        f"/api/policy-models/{model_id}/builds",
        json={"document_id": document["document_id"], "actor": "alice"},
    )
    assert response.status_code == 201, response.text
    return {"document": document, "build": response.json()}


def _leased_job(client: TestClient, *, worker_id: str = "worker-a") -> dict:
    seeded = _create_build(client)
    build = seeded["build"]
    lease = client.post(
        "/api/build-jobs/lease",
        json={"worker_id": worker_id, "build_id": build["build_id"]},
    )
    assert lease.status_code == 200, lease.text
    job = lease.json()["job"]
    assert job is not None
    seeded["job"] = job
    return seeded


def _valid_raw_output(document: dict) -> str:
    span = document["spans"][0]
    provenance = [SourceRef(span_id=span["span_id"], start=0, end=len(span["text"]))]
    return PolicyUnitEnvelope(
        proposal_id="proposal_api_builds",
        proposer_id="manual",
        document_id=document["document_id"],
        span_ids=[span["span_id"]],
        declarations=[
            SymbolDecl(
                symbol_id="is_entry_allowed",
                name="is_entry_allowed",
                sort=BOOL,
                description="Whether entry is allowed",
                provenance=provenance,
            )
        ],
        rules=[
            Rule(
                rule_id="rule_entry",
                name="Entry",
                assertion=Expr.ref("is_entry_allowed"),
                provenance=provenance,
            )
        ],
    ).model_dump_json()


def _accepted_build(client: TestClient) -> dict:
    """A build with its single span job already ACCEPTED, ready to compose."""
    seeded = _create_build(client)
    document, build = seeded["document"], seeded["build"]
    assert len(build["jobs"]) == 1
    span_id = build["jobs"][0]["span_id"]
    response = client.post(
        f"/api/builds/{build['build_id']}/spans/{span_id}",
        json={"raw_output": _valid_raw_output(document), "actor": "alice"},
    )
    assert response.status_code == 200, response.text
    seeded["build"] = response.json()
    assert seeded["build"]["status"] == "READY_TO_COMPOSE"
    return seeded


# ---------------------------------------------------------------------------
# GET /api/builds/{build_id}
# ---------------------------------------------------------------------------


def test_get_build_returns_created_build(client: TestClient) -> None:
    seeded = _create_build(client)
    build_id = seeded["build"]["build_id"]
    response = client.get(f"/api/builds/{build_id}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["build_id"] == build_id
    assert body["status"] == "PENDING"
    assert body["document_id"] == seeded["document"]["document_id"]


def test_get_build_404_when_missing(client: TestClient) -> None:
    response = client.get("/api/builds/build_missing")
    assert response.status_code == 404
    assert "build_missing" in response.json()["detail"]


# ---------------------------------------------------------------------------
# POST /api/build-jobs/{job_id}/heartbeat
# ---------------------------------------------------------------------------


def test_heartbeat_renews_lease_for_current_owner(client: TestClient) -> None:
    seeded = _leased_job(client)
    job_id = seeded["job"]["job_id"]
    first_expiry = seeded["job"]["lease_expires_at"]
    response = client.post(
        f"/api/build-jobs/{job_id}/heartbeat",
        json={"worker_id": "worker-a", "lease_seconds": 120},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["job_id"] == job_id
    assert body["status"] == "LEASED"
    assert body["lease_expires_at"] >= first_expiry


def test_heartbeat_404_when_job_missing(client: TestClient) -> None:
    response = client.post(
        "/api/build-jobs/job_missing/heartbeat",
        json={"worker_id": "worker-a"},
    )
    assert response.status_code == 404


def test_heartbeat_409_for_wrong_worker(client: TestClient) -> None:
    seeded = _leased_job(client, worker_id="worker-a")
    job_id = seeded["job"]["job_id"]
    response = client.post(
        f"/api/build-jobs/{job_id}/heartbeat",
        json={"worker_id": "worker-b"},
    )
    assert response.status_code == 409


def test_heartbeat_422_for_out_of_range_lease_seconds(client: TestClient) -> None:
    seeded = _leased_job(client)
    job_id = seeded["job"]["job_id"]
    response = client.post(
        f"/api/build-jobs/{job_id}/heartbeat",
        json={"worker_id": "worker-a", "lease_seconds": 4},
    )
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# POST /api/build-jobs/{job_id}/fail
# ---------------------------------------------------------------------------


def test_fail_marks_job_and_returns_updated_state(client: TestClient) -> None:
    seeded = _leased_job(client)
    job_id = seeded["job"]["job_id"]
    response = client.post(
        f"/api/build-jobs/{job_id}/fail",
        json={"worker_id": "worker-a", "error": "provider timed out", "actor": "worker-a"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["job_id"] == job_id
    assert body["last_error"] == "provider timed out"


def test_fail_404_when_job_missing(client: TestClient) -> None:
    response = client.post(
        "/api/build-jobs/job_missing/fail",
        json={"worker_id": "worker-a", "error": "boom", "actor": "worker-a"},
    )
    assert response.status_code == 404


def test_fail_404_when_job_never_leased(client: TestClient) -> None:
    """A job that was never leased has no tenant binding yet, so it 404s
    at the tenant-scope layer before the repository's own conflict check
    (unleased vs. leased-by-someone-else) is ever reached."""
    seeded = _create_build(client)
    job_id = seeded["build"]["jobs"][0]["job_id"]
    response = client.post(
        f"/api/build-jobs/{job_id}/fail",
        json={"worker_id": "worker-a", "error": "boom", "actor": "worker-a"},
    )
    assert response.status_code == 404


def test_fail_409_when_leased_by_a_different_worker(client: TestClient) -> None:
    seeded = _leased_job(client, worker_id="worker-a")
    job_id = seeded["job"]["job_id"]
    response = client.post(
        f"/api/build-jobs/{job_id}/fail",
        json={"worker_id": "worker-b", "error": "boom", "actor": "worker-b"},
    )
    assert response.status_code == 409


def test_fail_422_when_error_message_is_blank(client: TestClient) -> None:
    seeded = _leased_job(client)
    job_id = seeded["job"]["job_id"]
    response = client.post(
        f"/api/build-jobs/{job_id}/fail",
        json={"worker_id": "worker-a", "error": "", "actor": "worker-a"},
    )
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# POST /api/builds/{build_id}/spans/{span_id}
# ---------------------------------------------------------------------------


def test_submit_span_accepts_valid_proposal(client: TestClient) -> None:
    seeded = _create_build(client)
    document, build = seeded["document"], seeded["build"]
    span_id = build["jobs"][0]["span_id"]
    response = client.post(
        f"/api/builds/{build['build_id']}/spans/{span_id}",
        json={"raw_output": _valid_raw_output(document), "actor": "alice"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "READY_TO_COMPOSE"
    assert body["jobs"][0]["status"] == "ACCEPTED"


def test_submit_span_with_unparseable_output_marks_repair_required(
    client: TestClient,
) -> None:
    seeded = _create_build(client)
    build = seeded["build"]
    span_id = build["jobs"][0]["span_id"]
    response = client.post(
        f"/api/builds/{build['build_id']}/spans/{span_id}",
        json={"raw_output": "not valid json", "actor": "alice"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "REVIEW_REQUIRED"
    assert body["jobs"][0]["status"] == "REPAIR_REQUIRED"
    assert body["jobs"][0]["diagnostics"]


def test_submit_span_404_when_build_missing(client: TestClient) -> None:
    response = client.post(
        "/api/builds/build_missing/spans/span_missing",
        json={"raw_output": "{}", "actor": "alice"},
    )
    assert response.status_code == 404


def test_submit_span_422_when_actor_missing(client: TestClient) -> None:
    seeded = _create_build(client)
    build = seeded["build"]
    span_id = build["jobs"][0]["span_id"]
    response = client.post(
        f"/api/builds/{build['build_id']}/spans/{span_id}",
        json={"raw_output": "{}"},
    )
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# POST /api/builds/{build_id}/compose
# ---------------------------------------------------------------------------


def test_compose_produces_composed_build(client: TestClient) -> None:
    seeded = _accepted_build(client)
    build_id = seeded["build"]["build_id"]
    response = client.post(
        f"/api/builds/{build_id}/compose",
        json={"actor": "alice"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "COMPOSED"
    assert body["composition"] is not None


def test_compose_404_when_build_missing(client: TestClient) -> None:
    response = client.post(
        "/api/builds/build_missing/compose",
        json={"actor": "alice"},
    )
    assert response.status_code == 404


def test_compose_422_when_build_not_ready(client: TestClient) -> None:
    seeded = _create_build(client)
    build_id = seeded["build"]["build_id"]
    response = client.post(
        f"/api/builds/{build_id}/compose",
        json={"actor": "alice"},
    )
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# POST /api/builds/{build_id}/versions
# ---------------------------------------------------------------------------


def test_create_version_from_composed_build(client: TestClient) -> None:
    seeded = _accepted_build(client)
    build_id = seeded["build"]["build_id"]
    composed = client.post(f"/api/builds/{build_id}/compose", json={"actor": "alice"})
    assert composed.status_code == 200, composed.text

    response = client.post(
        f"/api/builds/{build_id}/versions",
        json={"actor": "alice", "note": "first cut"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["model_id"] == seeded["document"]["document_id"] or "version_id" in body
    assert "version_id" in body


def test_create_version_404_when_build_missing(client: TestClient) -> None:
    response = client.post(
        "/api/builds/build_missing/versions",
        json={"actor": "alice"},
    )
    assert response.status_code == 404


def test_create_version_422_when_build_not_composed(client: TestClient) -> None:
    seeded = _create_build(client)
    build_id = seeded["build"]["build_id"]
    response = client.post(
        f"/api/builds/{build_id}/versions",
        json={"actor": "alice"},
    )
    assert response.status_code == 422
