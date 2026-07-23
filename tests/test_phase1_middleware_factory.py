from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from starlette.requests import Request as StarletteRequest

from app.api import routes as api_routes
from app import main as app_main
from app.main import create_app
from app.observability.telemetry import current_request_id, metric_registry
from app.security.auth import Permission, Principal, Role
from app.security.dependencies import require_permission
from app.security.middleware import _rejection, _request_id
from app.storage import factory


def _request(headers: list[tuple[bytes, bytes]] | None = None) -> StarletteRequest:
    return StarletteRequest(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/test",
            "raw_path": b"/test",
            "query_string": b"",
            "headers": headers or [],
            "client": ("127.0.0.1", 1234),
            "server": ("testserver", 80),
        }
    )


@pytest.mark.parametrize(
    "request_id",
    ["request-1", "abc_DEF-123", "x" * 128],
)
def test_request_id_accepts_bounded_printable_client_values(request_id: str) -> None:
    request = _request([(b"x-request-id", request_id.encode("utf-8"))])
    assert _request_id(request) == request_id


@pytest.mark.parametrize(
    "request_id",
    ["", "x" * 129, "contains\nnewline", "contains\x00null", "unicode-π"],
)
def test_request_id_replaces_missing_oversized_or_control_values(request_id: str) -> None:
    headers = [] if request_id == "" else [(b"x-request-id", request_id.encode("utf-8"))]
    generated = _request_id(_request(headers))
    assert generated.startswith("req_")
    assert len(generated) == 36


def test_rejection_response_has_stable_shape_and_optional_challenge() -> None:
    request = _request()
    request.state.request_id = "request-123"
    response = _rejection(
        request,
        401,
        detail="Bearer authentication is required.",
        error_code="AUTH_REQUIRED",
        authenticate=True,
    )
    assert response.status_code == 401
    assert json.loads(response.body) == {
        "detail": "Bearer authentication is required.",
        "error_code": "AUTH_REQUIRED",
    }
    assert response.headers["x-request-id"] == "request-123"
    assert response.headers["www-authenticate"] == "Bearer"


def test_require_permission_rejects_missing_authentication_context() -> None:
    dependency = require_permission(Permission.READ)
    request = _request()
    with pytest.raises(HTTPException) as raised:
        dependency(request)
    assert raised.value.status_code == 401
    assert raised.value.detail == "authentication context is unavailable"


def test_require_permission_rejects_insufficient_role() -> None:
    dependency = require_permission(Permission.PUBLISH_POLICY)
    request = _request()
    request.state.principal = Principal(
        user_id="viewer",
        tenant_id="tenant",
        roles=(Role.VIEWER,),
    )
    with pytest.raises(HTTPException) as raised:
        dependency(request)
    assert raised.value.status_code == 403
    assert raised.value.detail == "Permission PUBLISH_POLICY is required."


def test_require_permission_returns_authorized_principal() -> None:
    dependency = require_permission(Permission.PUBLISH_POLICY)
    request = _request()
    principal = Principal(
        user_id="publisher",
        tenant_id="tenant",
        roles=(Role.PUBLISHER,),
    )
    request.state.principal = principal
    assert dependency(request) is principal


class FakeSQLiteRepository:
    def __init__(self, location: str) -> None:
        self.location = location


class FakePostgresRepository:
    def __init__(self, location: str) -> None:
        self.location = location


@pytest.fixture
def fake_repository_classes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(factory, "SQLiteRepository", FakeSQLiteRepository)
    monkeypatch.setattr(factory, "PostgresRepository", FakePostgresRepository)
    monkeypatch.delenv("POLICYPROOF_DATABASE_URL", raising=False)
    monkeypatch.delenv("POLICYPROOF_DB_PATH", raising=False)


@pytest.mark.usefixtures("fake_repository_classes")
def test_repository_factory_defaults_to_in_memory_sqlite() -> None:
    repository = factory.create_repository()
    assert isinstance(repository, FakeSQLiteRepository)
    assert repository.location == ":memory:"


@pytest.mark.usefixtures("fake_repository_classes")
def test_repository_factory_strips_sqlite_url_prefix() -> None:
    repository = factory.create_repository("sqlite:///data/policyproof.db")
    assert isinstance(repository, FakeSQLiteRepository)
    assert repository.location == "data/policyproof.db"


@pytest.mark.parametrize("scheme", ["postgres://", "postgresql://"])
@pytest.mark.usefixtures("fake_repository_classes")
def test_repository_factory_selects_postgres_for_supported_schemes(scheme: str) -> None:
    location = f"{scheme}db.example/policyproof"
    repository = factory.create_repository(location)
    assert isinstance(repository, FakePostgresRepository)
    assert repository.location == location


@pytest.mark.usefixtures("fake_repository_classes")
def test_repository_factory_explicit_location_wins_over_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POLICYPROOF_DATABASE_URL", "postgresql://environment/db")
    monkeypatch.setenv("POLICYPROOF_DB_PATH", "environment.sqlite")
    repository = factory.create_repository("explicit.sqlite")
    assert isinstance(repository, FakeSQLiteRepository)
    assert repository.location == "explicit.sqlite"


@pytest.mark.usefixtures("fake_repository_classes")
def test_repository_factory_database_url_wins_over_database_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POLICYPROOF_DATABASE_URL", "postgresql://environment/db")
    monkeypatch.setenv("POLICYPROOF_DB_PATH", "environment.sqlite")
    repository = factory.create_repository()
    assert isinstance(repository, FakePostgresRepository)
    assert repository.location == "postgresql://environment/db"


@pytest.mark.usefixtures("fake_repository_classes")
def test_repository_factory_uses_database_path_when_url_is_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POLICYPROOF_DB_PATH", "environment.sqlite")
    repository = factory.create_repository()
    assert isinstance(repository, FakeSQLiteRepository)
    assert repository.location == "environment.sqlite"


class StaticVerifier:
    def __init__(self, principal: Principal) -> None:
        self.principal = principal

    def verify(self, token: str, *, now: int | None = None) -> Principal:
        del token, now
        return self.principal


def _bootstrap_principal_app(
    principal: Principal,
    *,
    membership_roles: tuple[Role, ...],
    disabled: bool = False,
) -> FastAPI:
    application = create_app(
        auth_required=True,
        auth_secret="s" * 32,
        token_verifier=StaticVerifier(principal),
    )
    repository = application.state.repository
    repository.create_tenant(principal.tenant_id, name="Tenant", actor="test")
    repository.upsert_user(
        principal.user_id,
        email="user@example.test",
        display_name="User",
        disabled=disabled,
        actor="test",
    )
    repository.set_tenant_membership(
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        roles=tuple(role.value for role in membership_roles),
        actor="test",
    )
    return application


def test_authentication_middleware_binds_active_principal_and_tenant_repository() -> None:
    principal = Principal(
        user_id="reader",
        tenant_id="tenant-a",
        roles=(Role.VIEWER,),
        token_id="token-1",
        expires_at=int(time.time()) + 3600,
    )
    application = _bootstrap_principal_app(principal, membership_roles=(Role.VIEWER,))
    with TestClient(application) as client:
        response = client.get(
            "/api/session",
            headers={"Authorization": "Bearer accepted"},
        )
    assert response.status_code == 200
    assert response.json()["user_id"] == "reader"
    assert response.json()["tenant_id"] == "tenant-a"


def test_authentication_middleware_rejects_disabled_membership() -> None:
    principal = Principal(
        user_id="disabled",
        tenant_id="tenant-a",
        roles=(Role.VIEWER,),
        token_id="token-2",
        expires_at=int(time.time()) + 3600,
    )
    application = _bootstrap_principal_app(
        principal,
        membership_roles=(Role.VIEWER,),
        disabled=True,
    )
    with TestClient(application) as client:
        response = client.get(
            "/api/session",
            headers={"Authorization": "Bearer accepted"},
        )
    assert response.status_code == 403
    assert response.json()["error_code"] == "MEMBERSHIP_REQUIRED"


def test_authentication_middleware_rejects_token_roles_beyond_membership() -> None:
    principal = Principal(
        user_id="editor",
        tenant_id="tenant-a",
        roles=(Role.EDITOR,),
        token_id="token-3",
        expires_at=int(time.time()) + 3600,
    )
    application = _bootstrap_principal_app(principal, membership_roles=(Role.VIEWER,))
    with TestClient(application) as client:
        response = client.get(
            "/api/session",
            headers={"Authorization": "Bearer accepted"},
        )
    assert response.status_code == 403
    assert response.json()["error_code"] == "ROLE_MISMATCH"


def test_authentication_middleware_rejects_revoked_token() -> None:
    expires_at = int(time.time()) + 3600
    principal = Principal(
        user_id="reader",
        tenant_id="tenant-a",
        roles=(Role.VIEWER,),
        token_id="token-revoked",
        expires_at=expires_at,
    )
    application = _bootstrap_principal_app(principal, membership_roles=(Role.VIEWER,))
    application.state.repository.revoke_token(
        token_id="token-revoked",
        tenant_id="tenant-a",
        user_id="reader",
        expires_at=expires_at,
        actor="test",
    )
    with TestClient(application) as client:
        response = client.get(
            "/api/session",
            headers={"Authorization": "Bearer accepted"},
        )
    assert response.status_code == 401
    assert response.json()["error_code"] == "TOKEN_REVOKED"


def test_observability_middleware_preserves_valid_request_id_and_resets_context() -> None:
    metric_registry.reset()
    application = create_app(auth_required=False)

    @application.get("/context-check")
    def context_check() -> dict[str, str | None]:
        return {"request_id": current_request_id()}

    with TestClient(application) as client:
        response = client.get(
            "/context-check",
            headers={"X-Request-ID": "request-from-client"},
        )
    assert response.status_code == 200
    assert response.headers["x-request-id"] == "request-from-client"
    assert response.json()["request_id"] == "request-from-client"
    assert current_request_id() is None
    snapshot = metric_registry.snapshot()
    assert any(
        counter["name"] == "policyproof_http_requests"
        and counter["labels"] == {
            "method": "GET",
            "route": "/context-check",
            "status": "200",
        }
        and counter["value"] == 1
        for counter in snapshot["counters"]
    )


def test_unhandled_exception_is_sanitized_and_measured() -> None:
    metric_registry.reset()
    application = create_app(auth_required=False)

    @application.get("/boom")
    def boom() -> None:
        raise RuntimeError("sensitive internal detail")

    with TestClient(application, raise_server_exceptions=False) as client:
        response = client.get("/boom", headers={"X-Request-ID": "boom-request"})
    assert response.status_code == 500
    assert response.json() == {
        "detail": "An internal server error occurred.",
        "error_code": "INTERNAL_SERVER_ERROR",
    }
    assert "sensitive internal detail" not in response.text
    assert response.headers["x-request-id"] == "boom-request"
    snapshot = metric_registry.snapshot()
    assert any(
        counter["name"] == "policyproof_http_requests"
        and counter["labels"]["route"] == "/boom"
        and counter["labels"]["status"] == "500"
        for counter in snapshot["counters"]
    )


def test_create_app_uses_immutable_api_route_templates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert len(app_main._API_ROUTE_TEMPLATES) == 81
    monkeypatch.setattr(api_routes.router, "routes", [])
    application = create_app(db_path=":memory:")
    try:
        api_routes_for_app = [
            route
            for route in application.routes
            if str(getattr(route, "path", "")).startswith("/api/")
        ]
        api_paths = {getattr(route, "path", None) for route in api_routes_for_app}
        assert len(api_routes_for_app) == 81
        assert "/api/health" in api_paths
        assert "/api/audit-events" in api_paths
    finally:
        application.state.repository.close()
