from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from app.compiler.smtlib_compiler import VerificationQueryKind, verification_query_to_smt2
from app.compiler.z3_compiler import compile_policy
from app.dsl.ast import Claim, PolicyModule
from app.dsl.hashes import module_semantic_hash
from app.verifier.models import VerificationResult


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class VerificationBundle(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    bundle_version: str = "1.0"
    verification_id: str
    created_at: str
    policy_model: PolicyModule
    policy_semantic_hash: str
    claim: Claim
    result: VerificationResult
    normalized_translations: tuple[Mapping[str, Any], ...] = ()
    solver_queries: Mapping[str, str]
    solver_metadata: Mapping[str, str] = Field(default_factory=dict)
    audit_event_hashes: tuple[str, ...] = ()
    bundle_hash: str

    @model_validator(mode="after")
    def hash_matches_content(self) -> VerificationBundle:
        expected = bundle_digest(self.model_dump(mode="json", exclude={"bundle_hash"}))
        if self.bundle_hash != expected:
            raise ValueError("verification bundle hash does not match content")
        if module_semantic_hash(self.policy_model) != self.policy_semantic_hash:
            raise ValueError("verification bundle policy hash mismatch")
        object.__setattr__(
            self,
            "normalized_translations",
            tuple(MappingProxyType(dict(item)) for item in self.normalized_translations),
        )
        object.__setattr__(self, "solver_queries", MappingProxyType(dict(self.solver_queries)))
        object.__setattr__(self, "solver_metadata", MappingProxyType(dict(self.solver_metadata)))
        return self

    @field_serializer("normalized_translations")
    def serialize_translations(self, value: tuple[Mapping[str, Any], ...]) -> list[dict[str, Any]]:
        return [dict(item) for item in value]

    @field_serializer("solver_queries", "solver_metadata")
    def serialize_string_mapping(self, value: Mapping[str, str]) -> dict[str, str]:
        return dict(value)


def bundle_digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def create_verification_bundle(
    *,
    verification_id: str,
    module: PolicyModule,
    claim: Claim,
    result: VerificationResult,
    normalized_translations: tuple[dict[str, Any], ...] = (),
    audit_event_hashes: tuple[str, ...] = (),
    created_at: str | None = None,
) -> VerificationBundle:
    compiled = compile_policy(module)
    queries = {
        kind.value: verification_query_to_smt2(module, claim, kind, compiled=compiled)
        for kind in VerificationQueryKind
    }
    solver_metadata = {"primary_solver": z3_version()}
    secondary = result.evidence.secondary_solver_recheck
    if secondary is not None:
        solver_metadata.update(
            {
                "secondary_solver": secondary.solver,
                "secondary_solver_version": secondary.solver_version or "unknown",
                "secondary_recheck_status": secondary.status.value,
            }
        )
    payload: dict[str, Any] = {
        "bundle_version": "1.0",
        "verification_id": verification_id,
        "created_at": created_at or datetime.now(UTC).isoformat(),
        "policy_model": module.model_dump(mode="json"),
        "policy_semantic_hash": module_semantic_hash(module),
        "claim": claim.model_dump(mode="json"),
        "result": result.model_dump(mode="json"),
        "normalized_translations": list(normalized_translations),
        "solver_queries": queries,
        "solver_metadata": solver_metadata,
        "audit_event_hashes": list(audit_event_hashes),
    }
    payload["bundle_hash"] = bundle_digest(payload)
    return VerificationBundle.model_validate(payload)


def z3_version() -> str:
    import z3

    return str(z3.get_version_string())
