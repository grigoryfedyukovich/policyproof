from app.dsl.ast import Expr

from bench.policy_authoring_feedback.logic import formula
from bench.policy_disagreement.fresh_policies import FAMILIES
from bench.policy_disagreement.preservation import check, restricted
from bench.policy_disagreement.scope import (
    RESTRICTED_EQUAL,
    Scope,
    apprentice_read_control,
    extract_scope,
)
from bench.policy_disagreement.witness import cedar_domain


def scoped():
    domain = cedar_domain()
    source = FAMILIES["apprentice-bench"].source
    pattern = extract_scope(
        source, {"clause_id": "source:p0002", "excerpt": RESTRICTED_EQUAL}, domain.fields
    )
    return domain, apprentice_read_control(pattern, domain.fields)


def test_restriction_preserves_unrestricted_reads_for_both_suspension_values():
    domain, scope = scoped()
    baseline = formula("not edit and not member and approved", domain.fields)
    overscoped = formula("not edit and not member and approved and owner", domain.fields)
    rejected = check(baseline, overscoped, scope, domain)
    assert rejected["outside"]["status"] == "violated"
    assert rejected["outside"]["original"] and not rejected["outside"]["proposal"]
    assert not rejected["outside"]["in_scope"]
    patched = restricted(baseline, overscoped, scope)
    proof = check(baseline, patched, scope, domain)
    assert proof["status"] == "preserved"
    assert proof["outside_indices"] == []
    for suspended in (False, True):
        values = dict.fromkeys(domain.fields, False) | {"approved": True, "suspended": suspended}
        unrestricted = domain.rows.index(values)
        restricted_index = domain.rows.index(values | {"restricted": True})
        assert unrestricted not in proof["withdrawals"]
        assert restricted_index in proof["withdrawals"]
    assert len(proof["withdrawals"]) == 2


def test_forbidden_direction_is_separate_from_outside_scope():
    domain, scope = scoped()
    whole = Scope(
        Expr.boolean(True),
        "withdrawals",
        scope.extraction,
        scope.rule,
        scope.source_sha256,
        scope.citation,
        scope.provenance,
    )
    proof = check(Expr.boolean(False), Expr.ref("member"), whole, domain)
    assert proof["outside"]["status"] == "preserved"
    assert proof["direction"]["status"] == "violated"
    assert proof["direction"]["proposal"] and not proof["direction"]["original"]


def test_unknown_scope_preserves_the_unknown_status_and_keeps_the_signed_sets():
    domain = cedar_domain()
    proof = check(Expr.boolean(False), Expr.boolean(True), None, domain)
    assert proof["status"] == "unknown_scope"
    assert len(proof["additions"]) == 64
    assert proof["withdrawals"] == []
