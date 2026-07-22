from __future__ import annotations

import base64
import math
import time
from io import BytesIO
from pathlib import Path
from threading import RLock
from typing import Any

import jwt
import pytest
from app.documents.structure import (
    BoundingBox,
    FixtureOCRProvider,
    GapKind,
    OCRPageResult,
    StructureParser,
    VisualTextFragment,
    parse_pdf_bytes,
)
from app.dsl.ast import BOOL, PolicyModule, SymbolDecl
from app.evaluation.retrieval_certification import (
    RetrievalCertificationCase,
    run_retrieval_certification,
)
from app.main import create_app
from app.policy_builder.embedding_provider import (
    EmbeddingProviderError,
    OpenAICompatibleEmbeddingBackend,
)
from app.policy_builder.retrieval import DeterministicHashEmbedder
from app.security.auth import AuthError, Role
from app.security.oidc import OIDCSettings, OIDCTokenVerifier, StaticJWKSProvider
from app.storage.postgres import PostgresRepository
from fastapi.testclient import TestClient
from pypdf import PdfWriter


def _rsa_material() -> tuple[Any, dict[str, Any]]:
    from cryptography.hazmat.primitives.asymmetric import rsa

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = private.public_key().public_numbers()

    def encoded(value: int) -> str:
        raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    return private, {
        "kty": "RSA",
        "kid": "test-key",
        "use": "sig",
        "alg": "RS256",
        "n": encoded(numbers.n),
        "e": encoded(numbers.e),
    }


def _oidc_token(private: Any, *, audience: str = "policyproof-api", roles: Any = None) -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "iss": "https://issuer.example.test",
            "aud": audience,
            "sub": "oidc-user",
            "tenant": {"id": "tenant-oidc"},
            "realm_access": {"roles": roles or ["pp-viewer"]},
            "email": "oidc@example.test",
            "iat": now,
            "exp": now + 600,
            "jti": "oidc-token-1",
        },
        private,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )


def _oidc_verifier() -> tuple[OIDCTokenVerifier, Any]:
    private, public_jwk = _rsa_material()
    settings = OIDCSettings(
        issuer="https://issuer.example.test",
        audience="policyproof-api",
        tenant_claim="tenant.id",
        roles_claim="realm_access.roles",
        role_prefix="pp-",
    )
    return OIDCTokenVerifier(settings, StaticJWKSProvider({"keys": [public_jwk]})), private


def test_oidc_verifier_validates_signature_audience_and_claim_mapping() -> None:
    verifier, private = _oidc_verifier()
    principal = verifier.verify(_oidc_token(private, roles=["pp-reviewer", "unrelated-role"]))
    assert principal.user_id == "oidc-user"
    assert principal.tenant_id == "tenant-oidc"
    assert principal.roles == (Role.REVIEWER,)
    assert principal.email == "oidc@example.test"
    with pytest.raises(AuthError, match="validation failed"):
        verifier.verify(_oidc_token(private, audience="wrong-audience"))


def test_oidc_configuration_rejects_insecure_jwks_and_symmetric_algorithms() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        OIDCSettings(
            issuer="https://issuer.example.test",
            audience="api",
            jwks_url="http://issuer.example.test/jwks",
        )
    with pytest.raises(ValueError, match="asymmetric"):
        OIDCSettings(
            issuer="https://issuer.example.test",
            audience="api",
            allowed_algorithms=("HS256",),
        )


def test_oidc_authentication_integrates_with_membership_and_tenant_scope() -> None:
    verifier, private = _oidc_verifier()
    app = create_app(auth_required=True, token_verifier=verifier)
    repository = app.state.repository
    repository.create_tenant("tenant-oidc", name="OIDC tenant", actor="bootstrap")
    repository.upsert_user(
        "oidc-user",
        email="oidc@example.test",
        display_name="OIDC User",
        actor="bootstrap",
    )
    repository.set_tenant_membership(
        tenant_id="tenant-oidc",
        user_id="oidc-user",
        roles=(Role.VIEWER.value,),
        actor="bootstrap",
    )
    with TestClient(app) as client:
        response = client.get(
            "/api/session",
            headers={"Authorization": f"Bearer {_oidc_token(private)}"},
        )
    assert response.status_code == 200
    assert response.json()["tenant_id"] == "tenant-oidc"


def _blank_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


def test_pdf_ocr_fallback_preserves_page_and_visual_provenance() -> None:
    fragment = VisualTextFragment(
        fragment_id="ocr-fragment-1",
        page_number=1,
        text="Refunds require five hours of delay.",
        box=BoundingBox(x=72, y=700, width=240, height=12),
        source="OCR",
        confidence=0.98,
    )
    provider = FixtureOCRProvider(
        {
            1: OCRPageResult(
                page_number=1,
                text=fragment.text,
                confidence=0.98,
                fragments=(fragment,),
                provider="fixture",
                model="fixture-v1",
            )
        }
    )
    result = parse_pdf_bytes(_blank_pdf(), source_name="scan.pdf", ocr_provider=provider)
    assert result.parser == StructureParser.PDF_HYBRID
    assert result.document.normalized_text == fragment.text
    assert result.visual_fragments == (fragment,)
    assert result.document.metadata["pdf_ocr_page_count"] == 1
    assert not any(item.kind == GapKind.EMPTY_PDF_PAGE for item in result.gaps)


def test_low_confidence_ocr_is_blocking_and_not_ingested() -> None:
    provider = FixtureOCRProvider(
        {
            1: OCRPageResult(
                page_number=1,
                text="uncertain text",
                confidence=0.2,
                provider="fixture",
            )
        }
    )
    result = parse_pdf_bytes(
        _blank_pdf(),
        source_name="scan.pdf",
        ocr_provider=provider,
        min_ocr_confidence=0.8,
    )
    assert result.document.normalized_text == ""
    assert any(item.kind == GapKind.OCR_LOW_CONFIDENCE and item.blocking for item in result.gaps)


def test_structured_pdf_api_uses_configured_ocr_provider() -> None:
    provider = FixtureOCRProvider(
        {
            1: OCRPageResult(
                page_number=1,
                text="OCR policy clause.",
                confidence=0.99,
                provider="fixture",
            )
        }
    )
    app = create_app(ocr_provider=provider)
    with TestClient(app) as client:
        response = client.post(
            "/api/documents/structured",
            json={
                "source_name": "scan.pdf",
                "media_type": "application/pdf",
                "content_base64": base64.b64encode(_blank_pdf()).decode("ascii"),
                "actor": "tester",
            },
        )
    assert response.status_code == 201, response.text
    assert response.json()["parser"] == "PDF_HYBRID"
    assert response.json()["document"]["normalized_text"] == "OCR policy clause."


class _EmbeddingTransport:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def post_json(self, url: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"url": url, **kwargs})
        batch = kwargs["payload"]["input"]
        return {
            "data": [
                {"index": index, "embedding": [float(index + 1), 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]}
                for index, _ in enumerate(batch)
            ]
        }


def test_remote_embedding_backend_batches_validates_and_normalizes() -> None:
    transport = _EmbeddingTransport()
    backend = OpenAICompatibleEmbeddingBackend(
        endpoint="https://embeddings.example.test/v1/embeddings",
        api_key="secret",
        model="semantic-v1",
        dimensions=8,
        max_batch_size=2,
        transport=transport,
    )
    vectors = backend.embed(["a", "b", "c"])
    assert len(transport.calls) == 2
    assert len(vectors) == 3
    assert all(math.isclose(sum(value * value for value in vector), 1.0) for vector in vectors)
    assert transport.calls[0]["headers"]["Authorization"] == "Bearer secret"


def test_remote_embedding_backend_rejects_invalid_dimensions() -> None:
    class BadTransport:
        def post_json(self, url: str, **kwargs: Any) -> dict[str, Any]:
            return {"data": [{"index": 0, "embedding": [1.0]}]}

    backend = OpenAICompatibleEmbeddingBackend(
        endpoint="https://embeddings.example.test/v1/embeddings",
        api_key="secret",
        model="semantic-v1",
        dimensions=8,
        transport=BadTransport(),
    )
    with pytest.raises(EmbeddingProviderError, match="dimensions"):
        backend.embed(["a"])


def test_retrieval_certification_is_content_addressed() -> None:
    module = PolicyModule(
        module_id="retrieval-certification",
        declarations=(
            SymbolDecl(
                symbol_id="refund_delay",
                name="refund delay threshold",
                aliases=("delay hours",),
                sort=BOOL,
                description="Whether the required flight delay threshold is met",
            ),
            SymbolDecl(
                symbol_id="death_exception",
                name="death exception",
                sort=BOOL,
                description="Whether a bereavement exception applies",
            ),
        ),
        rules=(),
    )
    report = run_retrieval_certification(
        (
            RetrievalCertificationCase(
                case_id="delay-query",
                policy_model=module,
                query="flight delay hours required for refund",
                relevant_symbol_ids=("refund_delay",),
            ),
        ),
        embedder=DeterministicHashEmbedder(dimensions=64),
        k=2,
        minimum_recall_at_k=1.0,
        minimum_mrr=0.5,
    )
    assert report.passed
    assert report.recall_at_k == 1.0
    assert report.verify_content_hash()


def test_postgres_rls_migration_and_request_scope_contract() -> None:
    migration = Path("backend/app/storage/migrations/postgres/0003_tenant_rls.sql").read_text(
        encoding="utf-8"
    )
    assert "FORCE ROW LEVEL SECURITY" in migration
    assert "policyproof_current_tenant" in migration
    assert "annotation_projects" in migration
    assert "audit_event_isolation" in migration

    class FakeConnection:
        def __init__(self) -> None:
            self.calls: list[tuple[str, tuple[Any, ...]]] = []

        def __enter__(self) -> FakeConnection:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
            self.calls.append((sql, params))

    repository = object.__new__(PostgresRepository)
    repository._lock = RLock()
    repository._connection = FakeConnection()
    with repository.request_scope("tenant-a"):
        pass
    assert repository._connection.calls[0][1] == ("tenant-a",)
    assert repository._connection.calls[1][1] == ("off",)
