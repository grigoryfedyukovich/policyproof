"""Source-bound document normalization for policy formalization."""

from app.documents.models import NormalizedDocument, SourceSpan, SpanKind, TextPosition
from app.documents.normalization import normalize_document, normalize_text

__all__ = [
    "NormalizedDocument",
    "SourceSpan",
    "SpanKind",
    "TextPosition",
    "normalize_document",
    "normalize_text",
]
