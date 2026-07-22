from __future__ import annotations

import base64
from io import BytesIO
from typing import Any

import pytest
from app.documents.structure import (
    FixtureOCRProvider,
    GapKind,
    OCRPageResult,
    SourcePayload,
    StructureParser,
    parse_pdf_bytes,
    parse_source_payload,
)
from app.policy_builder.embedding_provider import (
    EmbeddingProviderError,
    OpenAICompatibleEmbeddingBackend,
    create_embedding_backend_from_env,
)
from app.policy_builder.retrieval import DeterministicHashEmbedder
from pydantic import ValidationError
from pypdf import PdfWriter


class StaticTransport:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls = 0

    def post_json(self, url: str, **kwargs: Any) -> Any:
        del url, kwargs
        self.calls += 1
        return self.response


def _backend(response: Any, *, dimensions: int = 8) -> OpenAICompatibleEmbeddingBackend:
    return OpenAICompatibleEmbeddingBackend(
        endpoint="https://embeddings.example.test/v1/embeddings",
        api_key="secret",
        model="embed-v1",
        dimensions=dimensions,
        transport=StaticTransport(response),
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"endpoint": "http://example.test", "api_key": "x", "model": "m", "dimensions": 8},
        {"endpoint": "https://example.test", "api_key": "", "model": "m", "dimensions": 8},
        {"endpoint": "https://example.test", "api_key": "x", "model": "", "dimensions": 8},
        {"endpoint": "https://example.test", "api_key": "x", "model": "m", "dimensions": 7},
        {
            "endpoint": "https://example.test",
            "api_key": "x",
            "model": "m",
            "dimensions": 65_537,
        },
        {
            "endpoint": "https://example.test",
            "api_key": "x",
            "model": "m",
            "dimensions": 8,
            "max_batch_size": 0,
        },
        {
            "endpoint": "https://example.test",
            "api_key": "x",
            "model": "m",
            "dimensions": 8,
            "max_batch_size": 2_049,
        },
    ],
)
def test_embedding_configuration_rejects_unsafe_values(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        OpenAICompatibleEmbeddingBackend(**kwargs)


@pytest.mark.parametrize(
    ("response", "message"),
    [
        ({"data": []}, "vector count"),
        ({"data": ["not-an-object"]}, "must be an object"),
        ({"data": [{"index": "0", "embedding": [1.0] * 8}]}, "malformed"),
        ({"data": [{"index": 0, "embedding": "not-a-list"}]}, "malformed"),
        ({"data": [{"index": 0, "embedding": [1.0]}]}, "dimensions"),
        ({"data": [{"index": 0, "embedding": ["x"] * 8}]}, "non-number"),
        ({"data": [{"index": 0, "embedding": [float("nan")] + [1.0] * 7}]}, "non-finite"),
        ({"data": [{"index": 0, "embedding": [float("inf")] + [1.0] * 7}]}, "non-finite"),
        ({"data": [{"index": 0, "embedding": [0.0] * 8}]}, "zero norm"),
    ],
)
def test_embedding_response_validation_rejects_malformed_vectors(
    response: dict[str, Any], message: str
) -> None:
    with pytest.raises(EmbeddingProviderError, match=message):
        _backend(response).embed(["a"])


@pytest.mark.parametrize("indexes", [(0, 0), (0, 2)])
def test_embedding_response_requires_contiguous_unique_indexes(indexes: tuple[int, int]) -> None:
    response = {
        "data": [
            {"index": indexes[0], "embedding": [1.0] + [0.0] * 7},
            {"index": indexes[1], "embedding": [0.0, 1.0] + [0.0] * 6},
        ]
    }
    with pytest.raises(EmbeddingProviderError, match="missing or duplicated"):
        _backend(response).embed(["a", "b"])


def test_embedding_response_is_reordered_by_provider_index() -> None:
    response = {
        "data": [
            {"index": 1, "embedding": [0.0, 2.0] + [0.0] * 6},
            {"index": 0, "embedding": [3.0] + [0.0] * 7},
        ]
    }
    vectors = _backend(response).embed(["a", "b"])
    assert vectors[0][0] == 1.0
    assert vectors[1][1] == 1.0


def test_empty_embedding_request_does_not_call_transport() -> None:
    transport = StaticTransport({"data": []})
    backend = OpenAICompatibleEmbeddingBackend(
        endpoint="https://example.test",
        api_key="secret",
        model="m",
        dimensions=8,
        transport=transport,
    )
    assert backend.embed([]) == []
    assert transport.calls == 0


def test_embedding_environment_uses_explicit_offline_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("POLICYPROOF_EMBEDDING_ENDPOINT", raising=False)
    monkeypatch.setenv("POLICYPROOF_HASH_EMBEDDING_DIMENSIONS", "64")
    backend = create_embedding_backend_from_env()
    assert isinstance(backend, DeterministicHashEmbedder)
    assert backend.dimensions == 64


def test_embedding_environment_rejects_partial_remote_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POLICYPROOF_EMBEDDING_ENDPOINT", "https://example.test")
    monkeypatch.delenv("POLICYPROOF_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("POLICYPROOF_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("POLICYPROOF_EMBEDDING_DIMENSIONS", raising=False)
    with pytest.raises(ValueError, match="required"):
        create_embedding_backend_from_env()


def _pdf(page_count: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=612, height=792)
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


def test_ocr_wrong_page_number_is_rejected() -> None:
    provider = FixtureOCRProvider(
        {1: OCRPageResult(page_number=2, text="clause", confidence=0.99, provider="fixture")}
    )
    with pytest.raises(ValueError, match="wrong page number"):
        parse_pdf_bytes(_pdf(), source_name="scan.pdf", ocr_provider=provider)


def test_ocr_provider_failure_becomes_blocking_gap() -> None:
    provider = FixtureOCRProvider({})
    result = parse_pdf_bytes(_pdf(), source_name="scan.pdf", ocr_provider=provider)
    kinds = {gap.kind for gap in result.gaps if gap.blocking}
    assert GapKind.OCR_UNAVAILABLE in kinds
    assert result.parser == StructureParser.PDF_TEXT


@pytest.mark.parametrize("confidence", [-0.01, 1.01])
def test_pdf_rejects_invalid_ocr_confidence_threshold(confidence: float) -> None:
    with pytest.raises(ValueError, match="min_ocr_confidence"):
        parse_pdf_bytes(_pdf(), source_name="scan.pdf", min_ocr_confidence=confidence)


def test_pdf_enforces_byte_and_page_limits() -> None:
    content = _pdf(2)
    with pytest.raises(ValueError, match="byte limit"):
        parse_pdf_bytes(content, source_name="scan.pdf", max_bytes=len(content) - 1)
    with pytest.raises(ValueError, match="page limit"):
        parse_pdf_bytes(content, source_name="scan.pdf", max_pages=1)


@pytest.mark.parametrize(
    "payload",
    [
        {"source_name": "a", "media_type": "text/plain"},
        {
            "source_name": "a",
            "media_type": "text/plain",
            "text": "x",
            "content_base64": "eA==",
        },
    ],
)
def test_source_payload_requires_exactly_one_content_source(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="exactly one"):
        SourcePayload.model_validate(payload)


def test_binary_source_rejects_invalid_base64_and_unsupported_media() -> None:
    with pytest.raises(ValueError, match="valid base64"):
        parse_source_payload(
            SourcePayload(
                source_name="bad.pdf",
                media_type="application/pdf",
                content_base64="%%%",
            )
        )
    with pytest.raises(ValueError, match="application/pdf"):
        parse_source_payload(
            SourcePayload(
                source_name="binary.bin",
                media_type="application/octet-stream",
                content_base64=base64.b64encode(b"x").decode(),
            )
        )


def test_multi_page_ocr_preserves_page_ranges_and_counts() -> None:
    provider = FixtureOCRProvider(
        {
            1: OCRPageResult(page_number=1, text="First clause.", confidence=0.99, provider="f"),
            2: OCRPageResult(page_number=2, text="Second clause.", confidence=0.99, provider="f"),
        }
    )
    result = parse_pdf_bytes(_pdf(2), source_name="scan.pdf", ocr_provider=provider)
    assert result.parser == StructureParser.PDF_HYBRID
    assert result.page_ranges == ((1, 0, 13), (2, 15, 29))
    assert result.document.metadata["pdf_ocr_page_count"] == 2
    assert result.document.normalized_text == "First clause.\n\nSecond clause."
