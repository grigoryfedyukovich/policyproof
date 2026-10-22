"""A source-preserving view for tasks that explicitly request a whole policy.

Segmentation is useful for local tasks, but a whole-policy CAR task needs its
headings, introductions and children in one coordinate space. No scope is inferred.
"""

from __future__ import annotations

import hashlib

from app.documents.models import NormalizedDocument, SourceSpan, SpanKind, TextPosition


def whole_policy_document(document: NormalizedDocument) -> NormalizedDocument:
    text = document.normalized_text
    if not text:
        raise ValueError("whole-policy CAR requires nonempty policy text")
    if len(document.spans) == 1 and document.spans[0].text == text:
        return document
    content_hash = hashlib.sha256(text.encode()).hexdigest()
    material = f"{document.document_id}:0:{len(text)}:{content_hash}"
    span = SourceSpan(
        span_id="span_" + hashlib.sha256(material.encode()).hexdigest()[:24],
        document_id=document.document_id, ordinal=0, kind=SpanKind.PARAGRAPH,
        text=text, normalized_start=0, normalized_end=len(text),
        start_position=TextPosition(line=1, column=1),
        end_position=TextPosition(line=text.count("\n") + 1,
                                  column=len(text.rsplit("\n", 1)[-1]) + 1),
        content_sha256=content_hash,
    )
    return NormalizedDocument(**{
        **document.model_dump(exclude={"spans"}), "spans": (span,),
    })
