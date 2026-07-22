from __future__ import annotations

from app.examples import demo_claims, park_policy
from app.main import app
from fastapi.testclient import TestClient


def test_health_and_verify_api() -> None:
    client = TestClient(app)
    assert client.get("/api/health").json()["status"] == "ok"
    response = client.post(
        "/api/verifications",
        json={
            "policy_model": park_policy().model_dump(mode="json"),
            "claim": demo_claims()["valid"].model_dump(mode="json"),
            "timeout_ms": 2000,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["finding"] == "VALID"
