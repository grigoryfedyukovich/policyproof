from __future__ import annotations

import json
import math
import os
import urllib.request
from collections.abc import Mapping, Sequence
from typing import Any, Protocol


class EmbeddingProviderError(RuntimeError):
    pass


class JSONTransport(Protocol):
    def post_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> Mapping[str, Any]: ...


class UrllibJSONTransport:
    def post_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> Mapping[str, Any]:
        request = urllib.request.Request(
            url,
            data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json", **headers},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
                decoded = json.loads(response.read().decode("utf-8"))
        except Exception as error:
            raise EmbeddingProviderError(
                f"embedding provider request failed: {type(error).__name__}"
            ) from error
        if not isinstance(decoded, dict):
            raise EmbeddingProviderError("embedding provider response must be a JSON object")
        return decoded


class OpenAICompatibleEmbeddingBackend:
    """Bounded adapter for OpenAI-compatible embedding endpoints.

    The adapter deliberately depends only on a small JSON HTTP contract and can be
    tested with an injected transport. Returned vectors are normalized before they
    enter retrieval so cosine scoring remains correct across providers.
    """

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str,
        model: str,
        dimensions: int,
        provider_name: str = "openai-compatible",
        timeout_seconds: float = 10.0,
        max_batch_size: int = 128,
        transport: JSONTransport | None = None,
    ) -> None:
        if not endpoint.startswith("https://"):
            raise ValueError("embedding endpoint must use HTTPS")
        if not api_key:
            raise ValueError("embedding API key is required")
        if not model:
            raise ValueError("embedding model is required")
        if dimensions < 8 or dimensions > 65_536:
            raise ValueError("dimensions must be between 8 and 65536")
        if max_batch_size < 1 or max_batch_size > 2048:
            raise ValueError("max_batch_size must be between 1 and 2048")
        self.endpoint = endpoint
        self.api_key = api_key
        self.model = model
        self.provider_name = provider_name
        self._dimensions = dimensions
        self.timeout_seconds = timeout_seconds
        self.max_batch_size = max_batch_size
        self.transport = transport or UrllibJSONTransport()

    @property
    def model_id(self) -> str:
        return f"{self.provider_name}:{self.model}:{self._dimensions}"

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed(self, texts: Sequence[str]) -> list[tuple[float, ...]]:
        if not texts:
            return []
        output: list[tuple[float, ...]] = []
        for offset in range(0, len(texts), self.max_batch_size):
            batch = list(texts[offset : offset + self.max_batch_size])
            payload: dict[str, Any] = {"model": self.model, "input": batch}
            payload["dimensions"] = self._dimensions
            response = self.transport.post_json(
                self.endpoint,
                headers={"Authorization": f"Bearer {self.api_key}"},
                payload=payload,
                timeout_seconds=self.timeout_seconds,
            )
            data = response.get("data")
            if not isinstance(data, list) or len(data) != len(batch):
                raise EmbeddingProviderError("embedding provider returned an invalid vector count")
            indexed: list[tuple[int, tuple[float, ...]]] = []
            for position, item in enumerate(data):
                if not isinstance(item, Mapping):
                    raise EmbeddingProviderError("embedding item must be an object")
                index = item.get("index", position)
                vector = item.get("embedding")
                if not isinstance(index, int) or not isinstance(vector, list):
                    raise EmbeddingProviderError("embedding item is malformed")
                if len(vector) != self._dimensions:
                    raise EmbeddingProviderError("embedding dimensions do not match configuration")
                try:
                    values = tuple(float(value) for value in vector)
                except (TypeError, ValueError) as error:
                    raise EmbeddingProviderError(
                        "embedding vector contains a non-number"
                    ) from error
                if not all(math.isfinite(value) for value in values):
                    raise EmbeddingProviderError("embedding vector contains a non-finite value")
                norm = math.sqrt(sum(value * value for value in values))
                if norm == 0:
                    raise EmbeddingProviderError("embedding vector has zero norm")
                indexed.append((index, tuple(value / norm for value in values)))
            ordered = sorted(indexed, key=lambda item: item[0])
            if [item[0] for item in ordered] != list(range(len(batch))):
                raise EmbeddingProviderError("embedding indexes are missing or duplicated")
            output.extend(item[1] for item in ordered)
        return output


def create_embedding_backend_from_env() -> Any:
    """Create the configured semantic backend or the explicit offline fallback."""

    from app.policy_builder.retrieval import DeterministicHashEmbedder

    endpoint = os.getenv("POLICYPROOF_EMBEDDING_ENDPOINT")
    if not endpoint:
        return DeterministicHashEmbedder(
            dimensions=int(os.getenv("POLICYPROOF_HASH_EMBEDDING_DIMENSIONS", "256"))
        )
    api_key = os.getenv("POLICYPROOF_EMBEDDING_API_KEY")
    model = os.getenv("POLICYPROOF_EMBEDDING_MODEL")
    dimensions = os.getenv("POLICYPROOF_EMBEDDING_DIMENSIONS")
    if not api_key or not model or not dimensions:
        raise ValueError(
            "POLICYPROOF_EMBEDDING_API_KEY, POLICYPROOF_EMBEDDING_MODEL, and "
            "POLICYPROOF_EMBEDDING_DIMENSIONS are required with an embedding endpoint"
        )
    return OpenAICompatibleEmbeddingBackend(
        endpoint=endpoint,
        api_key=api_key,
        model=model,
        dimensions=int(dimensions),
        provider_name=os.getenv("POLICYPROOF_EMBEDDING_PROVIDER", "openai-compatible"),
        timeout_seconds=float(os.getenv("POLICYPROOF_EMBEDDING_TIMEOUT_SECONDS", "10")),
        max_batch_size=int(os.getenv("POLICYPROOF_EMBEDDING_MAX_BATCH_SIZE", "128")),
    )
