import pytest
from app.dsl.ast import Expr
from app.translation.targets import TargetStatus, resolve_target


@pytest.mark.parametrize("value", [True, False])
@pytest.mark.parametrize("kind,status", [
    ("YES_NO_FACT", TargetStatus.NO_TARGET),
    ("OTHER", TargetStatus.UNSUPPORTED_QUESTION_FORM),
])
def test_unmatched_constants_never_enter_verification(value, kind, status):
    result = resolve_target(conclusion=Expr.boolean(value), matched=False,
                            question_kind=kind, audit_ok=False)
    assert result.status == status
    assert not result.verifier_eligible


@pytest.mark.parametrize("matched,audit_ok", [(False, True), (True, False), (False, False)])
def test_rejected_meaningful_candidates_remain_diagnostic(matched, audit_ok):
    result = resolve_target(conclusion=Expr.ref("may_open_valve"), matched=matched,
                            question_kind="YES_NO_PERMISSION", audit_ok=audit_ok)
    assert result.status == TargetStatus.DIAGNOSTIC_ONLY
    assert result.verifier_eligible


@pytest.mark.parametrize("value", [True, False])
def test_explicitly_matched_constants_keep_their_logical_meaning(value):
    result = resolve_target(conclusion=Expr.boolean(value), matched=True,
                            question_kind="YES_NO_FACT", audit_ok=True)
    assert result.status == TargetStatus.MATCHED
    assert result.verifier_eligible
