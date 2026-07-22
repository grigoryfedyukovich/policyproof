from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SpanKind(StrEnum):
    HEADING = "HEADING"
    PARAGRAPH = "PARAGRAPH"
    LIST_ITEM = "LIST_ITEM"
    TABLE_ROW = "TABLE_ROW"
    CODE_BLOCK = "CODE_BLOCK"


class TextPosition(FrozenModel):
    line: int = Field(ge=1)
    column: int = Field(ge=1)


class SourceSpan(FrozenModel):
    span_id: str
    document_id: str
    ordinal: int = Field(ge=0)
    kind: SpanKind
    text: str
    normalized_start: int = Field(ge=0)
    normalized_end: int = Field(ge=0)
    start_position: TextPosition
    end_position: TextPosition
    content_sha256: str

    @model_validator(mode="after")
    def valid_range(self) -> SourceSpan:
        if self.normalized_end < self.normalized_start:
            raise ValueError("normalized_end must be >= normalized_start")
        if not self.text:
            raise ValueError("source span text cannot be empty")
        return self


class NormalizedDocument(FrozenModel):
    document_id: str
    source_name: str
    media_type: str = "text/plain"
    raw_sha256: str
    normalized_sha256: str
    normalized_text: str
    spans: tuple[SourceSpan, ...]
    metadata: Mapping[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def spans_belong_to_document(self) -> NormalizedDocument:
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))
        previous_end = -1
        seen: set[str] = set()
        for expected_ordinal, span in enumerate(self.spans):
            if span.document_id != self.document_id:
                raise ValueError(f"span {span.span_id} belongs to a different document")
            if span.ordinal != expected_ordinal:
                raise ValueError("span ordinals must be contiguous and ordered")
            if span.span_id in seen:
                raise ValueError(f"duplicate span id: {span.span_id}")
            if span.normalized_start < previous_end:
                raise ValueError("source spans must not overlap")
            if self.normalized_text[span.normalized_start : span.normalized_end] != span.text:
                raise ValueError(f"span {span.span_id} text does not match normalized document")
            seen.add(span.span_id)
            previous_end = span.normalized_end
        return self

    @field_serializer("metadata")
    def serialize_metadata(self, value: Mapping[str, Any]) -> dict[str, Any]:
        return dict(value)

    def span_map(self) -> dict[str, SourceSpan]:
        return {span.span_id: span for span in self.spans}
