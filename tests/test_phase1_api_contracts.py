from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from app.documents.normalization import normalize_document
from app.examples import park_policy
from app.main import app as default_app
from app.main import create_app
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient


def _api_operations(application: Any) -> tuple[tuple[str, str], ...]:
    operations: list[tuple[str, str]] = []
    for route in application.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/api/"):
            continue
        for method in sorted(route.methods or ()):
            if method in {"HEAD", "OPTIONS"}:
                continue
            operations.append((method, route.path))
    return tuple(sorted(operations))


def _materialize_path(path: str) -> str:
    return re.sub(r"\{[^{}]+\}", "missing", path)


API_OPERATIONS = _api_operations(default_app)
PROTECTED_API_OPERATIONS = tuple(
    operation for operation in API_OPERATIONS if operation != ("GET", "/api/health")
)


@pytest.fixture(scope="module")
def protected_client() -> Iterator[TestClient]:
    application = create_app(auth_required=True, auth_secret="s" * 32)
    with TestClient(application) as client:
        yield client


def test_application_registers_exactly_81_api_operations() -> None:
    assert len(API_OPERATIONS) == 81
    assert len(set(API_OPERATIONS)) == 81


def test_documented_api_inventory_matches_registered_operations() -> None:
    inventory = Path("docs/api_inventory.md").read_text(encoding="utf-8")
    documented = {
        (method, path)
        for method, path in re.findall(
            r"^\| `([A-Z]+)` \| `([^`]+)` \|",
            inventory,
            flags=re.MULTILINE,
        )
    }
    assert documented == set(API_OPERATIONS)
    assert "PolicyProof exposes **81 API operations**" in inventory


@pytest.mark.parametrize(
    ("method", "path"),
    PROTECTED_API_OPERATIONS,
    ids=lambda value: value.replace("/api/", "") if isinstance(value, str) else value,
)
def test_every_protected_api_operation_rejects_missing_bearer_authentication(
    protected_client: TestClient,
    method: str,
    path: str,
) -> None:
    kwargs: dict[str, Any] = {}
    if method in {"POST", "PUT", "PATCH", "DELETE"}:
        kwargs["json"] = {}
    response = protected_client.request(method, _materialize_path(path), **kwargs)
    assert response.status_code == 401, (method, path, response.text)
    assert response.json() == {
        "detail": "Bearer authentication is required.",
        "error_code": "AUTH_REQUIRED",
    }
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["x-request-id"].startswith("req_")


@pytest.mark.parametrize(
    "authorization",
    [
        "",
        "Basic abc",
        "Bearer",
        "Bearer ",
        "bearer",
        "Token abc",
    ],
)
def test_authentication_header_shape_is_validated_before_route_input(
    protected_client: TestClient,
    authorization: str,
) -> None:
    headers = {"Authorization": authorization} if authorization else {}
    response = protected_client.post("/api/documents", headers=headers, json={})
    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_REQUIRED"
    assert response.headers["www-authenticate"] == "Bearer"


def test_invalid_token_is_sanitized_and_carries_request_id(
    protected_client: TestClient,
) -> None:
    response = protected_client.get(
        "/api/session",
        headers={
            "Authorization": "Bearer malformed",
            "X-Request-ID": "client-request-123",
        },
    )
    assert response.status_code == 401
    assert response.json()["error_code"] == "INVALID_TOKEN"
    assert "malformed" not in response.text
    assert response.headers["x-request-id"] == "client-request-123"


def test_public_health_remains_available_when_authentication_is_required(
    protected_client: TestClient,
) -> None:
    response = protected_client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["x-request-id"].startswith("req_")


def test_openapi_declares_bearer_security_for_all_protected_operations() -> None:
    application = create_app(auth_required=False)
    try:
        schema = application.openapi()
        assert schema["components"]["securitySchemes"]["BearerAuth"] == {
            "type": "http",
            "scheme": "bearer",
        }
        for method, path in API_OPERATIONS:
            operation = schema["paths"][path][method.lower()]
            if path == "/api/health":
                assert "security" not in operation
            else:
                assert operation["security"] == [{"BearerAuth": []}]
    finally:
        application.state.repository.close()


def test_read_only_operational_routes_succeed_in_local_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # This test asserts the LLM provider is disabled -- that must hold
    # regardless of whatever POLICYPROOF_LLM_PROVIDER happens to be set to
    # in the developer's own environment or repo-root .env (e.g. left over
    # from running bench/arc_bench.py against Ollama). LLMSettings.from_env()
    # reads real process environment, and app.llm.config's own .env auto-load
    # uses os.environ.setdefault, so once set it stays set for the rest of
    # the pytest session -- this test must not depend on session ordering or
    # ambient state to get "disabled".
    monkeypatch.delenv("POLICYPROOF_LLM_PROVIDER", raising=False)

    application = create_app(auth_required=False)
    with TestClient(application) as client:
        session = client.get("/api/session")
        assert session.status_code == 200
        assert session.json()["user_id"] == "development-user"
        assert session.json()["tenant_id"] == "default"

        documents = client.get("/api/documents")
        assert documents.status_code == 200
        assert documents.json() == {"documents": []}

        schema = client.get("/api/schemas/policy-unit")
        assert schema.status_code == 200
        assert schema.json()["title"] == "PolicyUnitEnvelope"

        llm = client.get("/api/llm/status")
        assert llm.status_code == 200
        assert llm.json()["credential_source"] is None

        audit = client.get("/api/audit-events")
        assert audit.status_code == 200
        assert isinstance(audit.json()["events"], list)

        verified = client.get("/api/audit-events/verify?full=true")
        assert verified.status_code == 200
        assert verified.json()["chain_valid"] is True


def test_render_and_source_coverage_routes_accept_typed_models() -> None:
    application = create_app(auth_required=False)
    module = park_policy()
    document = normalize_document(
        "Low-season admission costs 20. High-season admission costs 50.",
        source_name="policy.txt",
    )
    with TestClient(application) as client:
        rendered = client.post(
            "/api/policy-models/render",
            json={"policy_model": module.model_dump(mode="json")},
        )
        assert rendered.status_code == 200, rendered.text
        assert module.module_id in rendered.json()["text"]

        coverage = client.post(
            "/api/policy-models/source-coverage",
            json={
                "policy_model": module.model_dump(mode="json"),
                "document": document.model_dump(mode="json"),
                "minimum_accounted_ratio": 0.0,
            },
        )
        assert coverage.status_code == 200, coverage.text
        assert 0.0 <= coverage.json()["accounted_ratio"] <= 1.0


def test_api_models_forbid_unknown_request_fields() -> None:
    application = create_app(auth_required=False)
    with TestClient(application) as client:
        response = client.post(
            "/api/documents",
            json={
                "source_name": "policy.txt",
                "text": "A rule.",
                "unexpected": "must be rejected",
            },
        )
    assert response.status_code == 422
    errors = response.json()["detail"]
    assert any(error["type"] == "extra_forbidden" for error in errors)
