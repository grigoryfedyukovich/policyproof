from __future__ import annotations

import re
import tomllib
from pathlib import Path

from app import __version__
from app.main import create_app
from fastapi import FastAPI
from fastapi.routing import APIRoute

ROOT = Path(__file__).resolve().parents[1]


def _api_routes(app: FastAPI) -> list[APIRoute]:
    """Return API routes across eager and nested FastAPI router layouts."""
    pending = list(app.routes)
    routes: list[APIRoute] = []
    while pending:
        route = pending.pop()
        if isinstance(route, APIRoute):
            routes.append(route)
        included = getattr(route, "original_router", None)
        if included is not None:
            pending.extend(included.routes)
    return routes


def _route_permission(route: APIRoute) -> str | None:
    for dependency in route.dependant.dependencies:
        closure = getattr(dependency.call, "__closure__", None)
        if closure is None:
            continue
        for cell in closure:
            value = getattr(cell.cell_contents, "value", None)
            if isinstance(value, str):
                return value
    return None


def test_release_version_is_consistent_across_runtime_and_metadata() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["version"] == __version__ == "0.11.0"
    app = create_app()
    health_route = next(route for route in _api_routes(app) if route.path == "/api/health")
    payload = health_route.endpoint()
    assert payload["application_version"] == __version__
    assert payload["checkpoint_version"] == __version__


def test_documentation_index_links_resolve() -> None:
    index = ROOT / "docs" / "index.md"
    content = index.read_text(encoding="utf-8")
    links = re.findall(r"\[[^\]]+\]\(([^)]+)\)", content)
    assert links
    for target in links:
        if target.startswith(("http://", "https://", "#")):
            continue
        path = (index.parent / target.split("#", 1)[0]).resolve()
        assert path.exists(), f"broken documentation link: {target}"


def test_all_internal_markdown_links_resolve() -> None:
    missing: list[str] = []
    for source in [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        content = source.read_text(encoding="utf-8")
        for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", content):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            relative = target.split("#", 1)[0]
            if not relative:
                continue
            if not (source.parent / relative).resolve().exists():
                missing.append(f"{source.relative_to(ROOT)} -> {target}")
    assert not missing, "\n".join(missing)


def test_every_non_health_api_route_declares_authorization() -> None:
    app = create_app()
    missing = []
    for route in _api_routes(app):
        if not route.path.startswith("/api"):
            continue
        if route.path == "/api/health":
            assert _route_permission(route) is None
            continue
        if _route_permission(route) is None:
            missing.append(f"{sorted(route.methods)} {route.path}")
    assert not missing, "routes without explicit authorization:\n" + "\n".join(missing)


def test_sensitive_operational_routes_have_expected_permissions() -> None:
    app = create_app()
    permissions = {route.path: _route_permission(route) for route in _api_routes(app)}
    assert permissions["/metrics"] == "VIEW_METRICS"
    assert permissions["/api/audit-events"] == "VIEW_AUDIT"
    assert permissions["/api/policy-models/versions/{version_id}/publish"] == "PUBLISH_POLICY"
    assert permissions["/api/build-jobs/lease"] == "RUN_WORKER"
    assert permissions["/api/translations/validate"] == "VERIFY"


def test_api_inventory_matches_openapi_operation_count() -> None:
    app = create_app()
    operation_count = sum(1 for route in _api_routes(app) if route.path.startswith("/api"))
    inventory = (ROOT / "docs" / "api_inventory.md").read_text(encoding="utf-8")
    match = re.search(r"exposes \*\*(\d+) API operations\*\*", inventory)
    assert match is not None
    assert int(match.group(1)) == operation_count


def test_required_completion_documents_exist_and_are_nontrivial() -> None:
    names = (
        "completion_assessment.md",
        "system_reference.md",
        "test_strategy.md",
        "traceability_matrix.md",
        "roadmap_to_1.0.md",
        "release_checklist.md",
        "security_and_trust_model.md",
        "api_inventory.md",
    )
    for name in names:
        text = (ROOT / "docs" / name).read_text(encoding="utf-8")
        assert len(text.splitlines()) >= 20, name
        assert "TODO" not in text
