from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterable, Sequence
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import AliasDecl, Expr, ExprOp, PolicyModule, SymbolDecl

_TOKEN = re.compile(r"[a-z0-9_]+")


class EmbeddingBackend(Protocol):
    @property
    def model_id(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    def embed(self, texts: Sequence[str]) -> list[tuple[float, ...]]: ...


class DeterministicHashEmbedder:
    """Offline embedding backend for deterministic retrieval and fallback operation.

    It uses signed feature hashing over unigrams and adjacent token pairs. This is
    not a substitute for a production semantic embedding model, but it preserves the
    exact retrieval contract when a network provider is unavailable.
    """

    def __init__(self, dimensions: int = 256) -> None:
        if dimensions < 32 or dimensions > 4096:
            raise ValueError("dimensions must be between 32 and 4096")
        self._dimensions = dimensions

    @property
    def model_id(self) -> str:
        return f"policyproof-hash-embedding-v1-{self._dimensions}"

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed(self, texts: Sequence[str]) -> list[tuple[float, ...]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> tuple[float, ...]:
        tokens = _TOKEN.findall(text.casefold())
        features = list(tokens)
        features.extend(f"{left}::{right}" for left, right in zip(tokens, tokens[1:], strict=False))
        vector = [0.0] * self._dimensions
        for feature in features:
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=16).digest()
            index = int.from_bytes(digest[:8], "big") % self._dimensions
            sign = 1.0 if digest[8] & 1 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        if norm:
            vector = [value / norm for value in vector]
        return tuple(vector)


class SymbolEmbeddingRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol_id: str
    text: str
    embedding_model: str
    vector: tuple[float, ...]


class SymbolSearchHit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol_id: str
    name: str
    description: str
    semantic_score: float = Field(ge=-1, le=1)
    lexical_score: float = Field(ge=0, le=1)
    combined_score: float = Field(ge=-1, le=1)
    aliases: tuple[str, ...]


class MergeImpactPreview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_symbol_id: str
    target_symbol_id: str
    compatible: bool
    affected_rule_ids: tuple[str, ...]
    affected_alias_ids: tuple[str, ...]
    source_names: tuple[str, ...]
    target_names: tuple[str, ...]
    collisions: tuple[str, ...]
    warnings: tuple[str, ...]


def symbol_search_text(symbol: SymbolDecl) -> str:
    aliases = " ".join(symbol.aliases)
    return f"{symbol.name} {aliases} {symbol.description} {symbol.sort.model_dump_json()}".strip()


def build_symbol_embedding_records(
    module: PolicyModule,
    *,
    embedder: EmbeddingBackend | None = None,
) -> tuple[SymbolEmbeddingRecord, ...]:
    backend = embedder or DeterministicHashEmbedder()
    symbols = [item for item in module.declarations if isinstance(item, SymbolDecl)]
    texts = [symbol_search_text(symbol) for symbol in symbols]
    vectors = backend.embed(texts)
    if len(vectors) != len(symbols):
        raise ValueError("embedding backend returned an unexpected vector count")
    return tuple(
        SymbolEmbeddingRecord(
            symbol_id=symbol.symbol_id,
            text=text,
            embedding_model=backend.model_id,
            vector=vector,
        )
        for symbol, text, vector in zip(symbols, texts, vectors, strict=True)
    )


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        raise ValueError("embedding dimensions differ")
    return sum(a * b for a, b in zip(left, right, strict=True))


def _lexical_score(query: str, symbol: SymbolDecl) -> float:
    query_tokens = set(_TOKEN.findall(query.casefold()))
    symbol_tokens = set(_TOKEN.findall(symbol_search_text(symbol).casefold()))
    if not query_tokens:
        return 0.0
    return len(query_tokens & symbol_tokens) / len(query_tokens)


def search_symbols(
    module: PolicyModule,
    query: str,
    *,
    limit: int = 5,
    embedder: EmbeddingBackend | None = None,
    records: Iterable[SymbolEmbeddingRecord] | None = None,
    semantic_weight: float = 0.75,
) -> tuple[SymbolSearchHit, ...]:
    if not query.strip():
        raise ValueError("query is required")
    if limit < 1 or limit > 50:
        raise ValueError("limit must be between 1 and 50")
    if semantic_weight < 0 or semantic_weight > 1:
        raise ValueError("semantic_weight must be between 0 and 1")
    backend = embedder or DeterministicHashEmbedder()
    available = tuple(records or build_symbol_embedding_records(module, embedder=backend))
    by_id = {item.symbol_id: item for item in module.declarations if isinstance(item, SymbolDecl)}
    query_vector = backend.embed([query])[0]
    hits: list[SymbolSearchHit] = []
    for record in available:
        symbol = by_id.get(record.symbol_id)
        if symbol is None or record.embedding_model != backend.model_id:
            continue
        semantic = _cosine(query_vector, record.vector)
        lexical = _lexical_score(query, symbol)
        combined = semantic_weight * semantic + (1 - semantic_weight) * lexical
        hits.append(
            SymbolSearchHit(
                symbol_id=symbol.symbol_id,
                name=symbol.name,
                description=symbol.description,
                semantic_score=round(semantic, 8),
                lexical_score=round(lexical, 8),
                combined_score=round(combined, 8),
                aliases=tuple(symbol.aliases),
            )
        )
    return tuple(sorted(hits, key=lambda item: (-item.combined_score, item.symbol_id))[:limit])


def _expr_refs(expr: Expr) -> set[str]:
    found: set[str] = set()
    if expr.op == ExprOp.REF and expr.symbol_id is not None:
        found.add(expr.symbol_id)
    if expr.arg is not None:
        found.update(_expr_refs(expr.arg))
    for arg in expr.args:
        found.update(_expr_refs(arg))
    if expr.left is not None:
        found.update(_expr_refs(expr.left))
    if expr.right is not None:
        found.update(_expr_refs(expr.right))
    if expr.antecedent is not None:
        found.update(_expr_refs(expr.antecedent))
    if expr.consequent is not None:
        found.update(_expr_refs(expr.consequent))
    return found


def preview_symbol_merge(
    module: PolicyModule,
    *,
    source_symbol_id: str,
    target_symbol_id: str,
) -> MergeImpactPreview:
    if source_symbol_id == target_symbol_id:
        raise ValueError("source and target symbols must differ")
    symbols = {item.symbol_id: item for item in module.declarations if isinstance(item, SymbolDecl)}
    try:
        source = symbols[source_symbol_id]
        target = symbols[target_symbol_id]
    except KeyError as error:
        raise ValueError(f"unknown symbol: {error.args[0]}") from error
    affected_rules = tuple(
        rule.rule_id
        for rule in module.rules
        if source_symbol_id in (_expr_refs(rule.guard) | _expr_refs(rule.assertion))
    )
    affected_aliases = tuple(
        item.alias_id
        for item in module.declarations
        if isinstance(item, AliasDecl) and item.target_symbol_id == source_symbol_id
    )
    source_names = tuple(dict.fromkeys((source.name, *source.aliases)))
    target_names = tuple(dict.fromkeys((target.name, *target.aliases)))
    collisions = tuple(
        sorted(
            {
                left
                for left in source_names
                for right in target_names
                if left.casefold().strip() == right.casefold().strip()
            }
        )
    )
    compatible = source.sort == target.sort
    warnings: list[str] = []
    if not compatible:
        warnings.append("Declared sorts differ; this merge must be rejected.")
    if affected_rules:
        warnings.append(f"The merge rewrites {len(affected_rules)} rule(s).")
    if affected_aliases:
        warnings.append(f"The merge retargets {len(affected_aliases)} alias declaration(s).")
    if collisions:
        warnings.append("The symbols already share a canonical name or alias.")
    return MergeImpactPreview(
        source_symbol_id=source_symbol_id,
        target_symbol_id=target_symbol_id,
        compatible=compatible,
        affected_rule_ids=affected_rules,
        affected_alias_ids=affected_aliases,
        source_names=source_names,
        target_names=target_names,
        collisions=collisions,
        warnings=tuple(warnings),
    )
