from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import PolicyModule
from app.policy_builder.retrieval import EmbeddingBackend, search_symbols


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RetrievalCertificationCase(FrozenModel):
    case_id: str
    policy_model: PolicyModule
    query: str
    relevant_symbol_ids: tuple[str, ...]


class RetrievalCaseResult(FrozenModel):
    case_id: str
    ranked_symbol_ids: tuple[str, ...]
    first_relevant_rank: int | None = Field(default=None, ge=1)
    top1_correct: bool
    recalled_at_k: bool


class RetrievalCertificationReport(FrozenModel):
    report_version: str = "0.10"
    embedding_model: str
    dimensions: int = Field(ge=1)
    case_count: int = Field(ge=0)
    k: int = Field(ge=1)
    top1_accuracy: float = Field(ge=0, le=1)
    recall_at_k: float = Field(ge=0, le=1)
    mean_reciprocal_rank: float = Field(ge=0, le=1)
    minimum_recall_at_k: float = Field(ge=0, le=1)
    minimum_mrr: float = Field(ge=0, le=1)
    passed: bool
    failures: tuple[str, ...]
    cases: tuple[RetrievalCaseResult, ...]
    content_sha256: str

    def verify_content_hash(self) -> bool:
        payload = self.model_dump(mode="json", exclude={"content_sha256"})
        return _sha256(payload) == self.content_sha256


def _sha256(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def run_retrieval_certification(
    cases: Sequence[RetrievalCertificationCase],
    *,
    embedder: EmbeddingBackend,
    k: int = 5,
    minimum_recall_at_k: float = 0.9,
    minimum_mrr: float = 0.8,
) -> RetrievalCertificationReport:
    if k < 1 or k > 50:
        raise ValueError("k must be between 1 and 50")
    if not 0 <= minimum_recall_at_k <= 1 or not 0 <= minimum_mrr <= 1:
        raise ValueError("thresholds must be between 0 and 1")
    results: list[RetrievalCaseResult] = []
    for case in cases:
        if not case.relevant_symbol_ids:
            raise ValueError(f"case {case.case_id} has no relevant symbols")
        hits = search_symbols(case.policy_model, case.query, limit=k, embedder=embedder)
        ranked = tuple(item.symbol_id for item in hits)
        relevant = set(case.relevant_symbol_ids)
        first_rank = next(
            (index for index, symbol_id in enumerate(ranked, start=1) if symbol_id in relevant),
            None,
        )
        results.append(
            RetrievalCaseResult(
                case_id=case.case_id,
                ranked_symbol_ids=ranked,
                first_relevant_rank=first_rank,
                top1_correct=bool(ranked and ranked[0] in relevant),
                recalled_at_k=first_rank is not None,
            )
        )
    count = len(results)
    top1 = sum(item.top1_correct for item in results) / count if count else 0.0
    recall = sum(item.recalled_at_k for item in results) / count if count else 0.0
    mrr = (
        sum(
            0.0 if item.first_relevant_rank is None else 1 / item.first_relevant_rank
            for item in results
        )
        / count
        if count
        else 0.0
    )
    failures: list[str] = []
    if recall < minimum_recall_at_k:
        failures.append(f"recall@{k} {recall:.4f} is below required {minimum_recall_at_k:.4f}")
    if mrr < minimum_mrr:
        failures.append(f"MRR {mrr:.4f} is below required {minimum_mrr:.4f}")
    payload = {
        "report_version": "0.10",
        "embedding_model": embedder.model_id,
        "dimensions": embedder.dimensions,
        "case_count": count,
        "k": k,
        "top1_accuracy": round(top1, 8),
        "recall_at_k": round(recall, 8),
        "mean_reciprocal_rank": round(mrr, 8),
        "minimum_recall_at_k": minimum_recall_at_k,
        "minimum_mrr": minimum_mrr,
        "passed": not failures,
        "failures": tuple(failures),
        "cases": tuple(results),
    }
    return RetrievalCertificationReport(
        report_version="0.10",
        embedding_model=embedder.model_id,
        dimensions=embedder.dimensions,
        case_count=count,
        k=k,
        top1_accuracy=round(top1, 8),
        recall_at_k=round(recall, 8),
        mean_reciprocal_rank=round(mrr, 8),
        minimum_recall_at_k=minimum_recall_at_k,
        minimum_mrr=minimum_mrr,
        passed=not failures,
        failures=tuple(failures),
        cases=tuple(results),
        content_sha256=_sha256(_jsonable(payload)),
    )


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return value
