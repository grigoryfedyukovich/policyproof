"""Verify independent claims with a shared compiled policy."""

from __future__ import annotations

from collections.abc import Iterable

from app.compiler.z3_compiler import compile_policy
from app.dsl.ast import Claim, PolicyModule
from app.verifier.models import VerificationResult
from app.verifier.verification import verify_claim


def verify_many(
    policy: PolicyModule,
    claims: Iterable[Claim],
    *,
    timeout_ms: int = 2_000,
) -> list[VerificationResult]:
    """Compile the policy once and verify each claim in input order.

    Each claim uses its own premise and returns the same evidence as a
    single-claim check. An invalid policy raises before the iterable is
    consumed. The timeout is forwarded to the verifier for each claim.
    """
    if type(timeout_ms) is not int or timeout_ms <= 0:
        raise ValueError("timeout_ms must be a positive integer")
    compiled = compile_policy(policy)
    return [
        verify_claim(policy, claim, compiled=compiled, timeout_ms=timeout_ms) for claim in claims
    ]
