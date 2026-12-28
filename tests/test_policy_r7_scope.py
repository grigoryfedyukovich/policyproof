import pytest
from app.compiler.evaluator import evaluate

from bench.policy_disagreement.fresh_policies import FAMILIES
from bench.policy_disagreement.scope import RESTRICTED_EQUAL, apprentice_read_control, extract_scope
from bench.policy_disagreement.witness import cedar_domain


def test_exact_citation_and_companion_limit_apprentice_scope():
    fields = cedar_domain().fields
    source = FAMILIES["apprentice-bench"].source
    citation = {"clause_id": "source:p0002", "excerpt": RESTRICTED_EQUAL}
    scope = extract_scope(source, citation, fields)
    assert scope.direction == "withdrawals"
    assert scope.extraction == "clause_pattern"
    assert len(scope.provenance) == 2
    facts = dict.fromkeys(fields, False) | {"restricted": True, "approved": True}
    assert evaluate(scope.expression, facts)
    assert not evaluate(scope.expression, facts | {"restricted": False})
    approved_owner_member_read = facts | {"member": True, "owner": True}
    assert not evaluate(scope.expression, approved_owner_member_read)
    assert evaluate(scope.expression, approved_owner_member_read | {"approved": False})
    manual = apprentice_read_control(scope, fields)
    assert manual.extraction == "manual_control"
    assert not evaluate(manual.expression, approved_owner_member_read | {"approved": False})
    assert extract_scope(source.split(" The exception")[0], citation, fields) is None


def test_unknown_or_inexact_citation_never_receives_an_assumed_scope():
    fields = cedar_domain().fields
    source = FAMILIES["loan-desk"].source
    citation = {
        "clause_id": "source:p0001",
        "excerpt": "A read request qualifies if exactly one of membership and ownership holds.",
    }
    assert extract_scope(source, citation, fields) is None
    with pytest.raises(ValueError, match="absent"):
        extract_scope(source, citation | {"excerpt": "All requests shall be approved."}, fields)


def test_role_requirement_limits_both_action_and_dimension():
    fields = cedar_domain().fields
    scope = extract_scope(
        FAMILIES["loan-desk"].source,
        {
            "clause_id": "source:p0002",
            "excerpt": "A restricted document also requires owner status for reading.",
        },
        fields,
    )
    facts = dict.fromkeys(fields, False) | {"restricted": True}
    assert evaluate(scope.expression, facts)
    assert not evaluate(scope.expression, facts | {"owner": True})
    assert not evaluate(scope.expression, facts | {"edit": True})
