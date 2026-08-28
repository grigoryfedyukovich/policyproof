from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel

from app.llm.provider import ProviderResult, StructuredOutputProvider

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class _CacheRecord:
    parsed_json: str
    provider: str
    model_name: str
    response_id: str | None
    request_id: str | None
    usage: dict[str, Any] | None
    metadata: dict[str, Any]
    created_at: float
    touched_at: float


class StructuredOutputCache:
    """Bounded TTL/LRU cache keyed by exact prompt, payload, schema, and model."""

    def __init__(self, *, max_entries: int = 512, ttl_seconds: int = 86_400) -> None:
        if max_entries <= 0 or ttl_seconds <= 0:
            raise ValueError("cache limits must be positive")
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._entries: OrderedDict[str, _CacheRecord] = OrderedDict()
        self._lock = threading.RLock()

    def get(self, key: str, schema: type[T]) -> ProviderResult[T] | None:
        with self._lock:
            self._prune_locked()
            record = self._entries.get(key)
            if record is None:
                return None
            now = time.time()
            touched = _CacheRecord(
                parsed_json=record.parsed_json,
                provider=record.provider,
                model_name=record.model_name,
                response_id=record.response_id,
                request_id=record.request_id,
                usage=None if record.usage is None else dict(record.usage),
                metadata=dict(record.metadata),
                created_at=record.created_at,
                touched_at=now,
            )
            self._entries[key] = touched
            self._entries.move_to_end(key)
            return ProviderResult(
                parsed=schema.model_validate_json(touched.parsed_json),
                provider=touched.provider,
                model_name=touched.model_name,
                response_id=touched.response_id,
                request_id=touched.request_id,
                usage=touched.usage,
                metadata={**touched.metadata, "cache_hit": True},
            )

    def put(self, key: str, result: ProviderResult[T]) -> None:
        now = time.time()
        with self._lock:
            self._entries[key] = _CacheRecord(
                parsed_json=result.parsed.model_dump_json(),
                provider=result.provider,
                model_name=result.model_name,
                response_id=result.response_id,
                request_id=result.request_id,
                usage=None if result.usage is None else dict(result.usage),
                metadata={**result.metadata, "cache_hit": False},
                created_at=now,
                touched_at=now,
            )
            self._entries.move_to_end(key)
            self._prune_locked()

    def _prune_locked(self) -> None:
        cutoff = time.time() - self.ttl_seconds
        for key, record in list(self._entries.items()):
            if record.touched_at < cutoff:
                self._entries.pop(key, None)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)


class CachingStructuredOutputProvider:
    """Exact semantic cache wrapper for any structured-output provider."""

    def __init__(
        self,
        provider: StructuredOutputProvider,
        *,
        max_entries: int = 512,
        ttl_seconds: int = 86_400,
    ) -> None:
        self.provider = provider
        self.provider_name = provider.provider_name
        self.model_name = provider.model_name
        self.cache = StructuredOutputCache(
            max_entries=max_entries,
            ttl_seconds=ttl_seconds,
        )

    def generate(
        self,
        *,
        schema: type[T],
        system_prompt: str,
        payload: dict[str, Any],
        max_output_tokens: int,
        coerce: Callable[[Any], Any] | None = None,
    ) -> ProviderResult[T]:
        key_payload = {
            "provider": self.provider_name,
            "model": self.model_name,
            "schema": schema.model_json_schema(),
            "system_prompt": system_prompt,
            "payload": payload,
            "max_output_tokens": max_output_tokens,
        }
        # coerce is deterministic behavior tied to this build of the code,
        # not request data -- deliberately NOT part of the cache key (it
        # isn't JSON-serializable either).
        key = hashlib.sha256(
            json.dumps(
                key_payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
        cached = self.cache.get(key, schema)
        if cached is not None:
            return cached
        result = self.provider.generate(
            schema=schema,
            system_prompt=system_prompt,
            payload=payload,
            max_output_tokens=max_output_tokens,
            coerce=coerce,
        )
        self.cache.put(key, result)
        return result
