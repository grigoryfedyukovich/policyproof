from unittest.mock import patch

import pytest
from app.dsl.ast import Expr
from app.dsl.typecheck import DSLValidationError
from app.examples import demo_claims, park_policy
from app.verifier import batch
from app.verifier.models import Finding
from app.verifier.verification import verify_claim


def test_batch_reuses_policy_and_preserves_order_evidence_and_repeated_ids():
    policy = park_policy()
    claims = list(demo_claims().values())
    claims.insert(1, claims[1].model_copy(update={"claim_id": claims[0].claim_id}))
    with patch.object(batch, "compile_policy", wraps=batch.compile_policy) as compile_once:
        results = batch.verify_many(policy, iter(claims))
    compile_once.assert_called_once_with(policy)
    assert results == [verify_claim(policy, claim) for claim in claims]
    assert results[0].claim_id == results[1].claim_id
    assert results[0].finding is Finding.VALID
    assert results[1].finding is Finding.INVALID
    assert results[3].finding is Finding.SATISFIABLE_BUT_NOT_ENTAILED


def test_batch_handles_empty_iterables_and_invalid_claims_independently():
    policy = park_policy()
    claim = demo_claims()["valid"]
    invalid = claim.model_copy(update={"conclusion": Expr.ref("missing")})
    assert batch.verify_many(policy, iter(())) == []
    assert [r.finding for r in batch.verify_many(policy, [invalid, claim])] == [
        Finding.POLICY_MODEL_INVALID,
        Finding.VALID,
    ]


def test_invalid_policy_does_not_consume_claims():
    policy = park_policy()
    invalid_rule = policy.rules[0].model_copy(update={"assertion": Expr.ref("missing")})
    invalid = policy.model_copy(update={"rules": (invalid_rule,)})
    claim = demo_claims()["valid"]
    claims = iter((claim,))
    with pytest.raises(DSLValidationError, match="unknown symbol"):
        batch.verify_many(invalid, claims)
    assert next(claims) == claim


@pytest.mark.parametrize("timeout_ms", [0, -1, False, 0.5])
def test_batch_rejects_invalid_timeouts(timeout_ms):
    with pytest.raises(ValueError, match="positive integer"):
        batch.verify_many(park_policy(), [], timeout_ms=timeout_ms)
