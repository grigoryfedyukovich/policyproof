"""Project citation metadata onto the existing normalized policy source.

Semantic CAR fields are never rewritten. Legacy fills and prompts stay intact.
Exact source membership is checked before projecting any quoted excerpt.
"""

from __future__ import annotations

import hashlib
import re

from app.documents.normalization import normalize_text
from app.llm.schemas import AtomListEnvelope


def align_car_source(car: AtomListEnvelope, *, supplied_source: str,
                     canonical_source: str) -> tuple[AtomListEnvelope, dict]:
    if normalize_text(supplied_source) != canonical_source:
        raise ValueError("CAR prompt source does not match the normalized active policy span")
    receipt = {"version": "car-source-alignment-v1",
               "supplied_source_sha256": hashlib.sha256(supplied_source.encode()).hexdigest(),
               "canonical_source_sha256": hashlib.sha256(canonical_source.encode()).hexdigest(),
               "changes": [], "semantic_fields_changed": False}
    if supplied_source == canonical_source:
        return car, receipt
    # A sentinel preserves prefix-boundary whitespace while applying exactly the
    # document normalizer. Cross-boundary composition is checked by exact slicing.
    marker = "\ue000"
    while marker in supplied_source:
        marker += "\ue000"

    def offset(at: int) -> int:
        return len(normalize_text(supplied_source[:at] + marker)) - len(marker)

    def project(excerpt: dict) -> dict:
        start, end, quote = excerpt["start"], excerpt["end"], excerpt["quote"]
        if not (0 <= start < end <= len(supplied_source)) or supplied_source[start:end] != quote:
            raise ValueError("legacy CAR excerpt is not exact in its supplied prompt source")
        new_start, new_end = offset(start), offset(end)
        new_quote = normalize_text(quote)
        if not new_quote or canonical_source[new_start:new_end] != new_quote:
            raise ValueError("CAR excerpt crosses an unsupported normalization boundary")
        return {"start": new_start, "end": new_end, "quote": new_quote}

    def quote(value: str | None, path: str) -> str | None:
        if not value:
            return value
        starts = [m.start() for m in re.finditer(f"(?={re.escape(value)})", supplied_source)]
        if not starts:
            # Never turn an invented/nonverbatim quote into exact evidence.
            # Existing preflight/compiler checks still handle this field.
            if value in canonical_source:
                raise ValueError("legacy CAR quote is not exact in its supplied prompt source")
            return value
        projected = [project({"start": at, "end": at + len(value), "quote": value})
                     for at in starts]
        replacement = projected[0]["quote"]
        if any(e["quote"] != replacement for e in projected):
            raise ValueError("CAR quote normalization is occurrence-dependent")
        if replacement != value:
            receipt["changes"].append({"path": path, "original": value,
                                       "canonical": replacement})
        return replacement

    def excerpt(value: dict, path: str) -> dict:
        projected = project(value)
        if projected != value:
            receipt["changes"].append({"path": path, "original": value,
                                       "canonical": projected})
        return projected

    raw = car.model_dump(mode="json")
    for i, atom in enumerate(raw["atoms"]):
        for field in ("source_quote", "scope_quote"):
            atom[field] = quote(atom[field], f"atoms.{i}.{field}")
        if atom["unsupported"]:
            atom["unsupported"]["text"] = quote(atom["unsupported"]["text"], f"atoms.{i}.unsupported.text")
        if atom["source_evidence"]:
            atom["source_evidence"] = excerpt(atom["source_evidence"], f"atoms.{i}.source_evidence")
    for i, scope in enumerate(raw["scope_definitions"]):
        scope["evidence"] = excerpt(scope["evidence"], f"scope_definitions.{i}.evidence")
        scope["members"] = [excerpt(member, f"scope_definitions.{i}.members.{j}")
                            for j, member in enumerate(scope["members"])]
    return AtomListEnvelope.model_validate(raw), receipt
