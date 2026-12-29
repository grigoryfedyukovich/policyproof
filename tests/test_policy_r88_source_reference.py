from copy import deepcopy

import pytest

from bench.policy_authoring_feedback.logic import formula
from bench.policy_disagreement import r88_source_reference as reference
from bench.policy_disagreement import r88_source_rescore as rescore
from bench.policy_disagreement.r8_synthesis import bits
from bench.policy_disagreement.witness import cedar_domain


def baseline():
    domain = cedar_domain()
    rule = "not suspended and ((member and (not restricted or approved)) or (owner and not edit))"
    vector = bits(domain.table(formula(rule, domain.fields)))
    return domain, {
        "cedar": (
            "permit(principal, action, resource) when { !principal.suspended && "
            "((principal.member && (!resource.restricted || context.approved)) || "
            f"{reference.OWNER_BRANCH}) }};"
        ),
        "vector": vector,
        "requests": {
            "request-01": {"completions": [24]},
            "request-06": {"completions": [16, 20]},
        },
        "reserved": list(range(16, 64)),
    }


def test_reference_changes_only_reviewed_owner_read_profiles():
    domain, original = baseline()
    snapshot = deepcopy(original)
    revised, changes = reference.owner_reference(
        original, {16: "deny", 17: "deny", 24: "allow", 25: "allow"}, domain
    )
    assert original == snapshot
    assert [row["index"] for row in changes] == [16, 17]
    assert all(row["before"] == "allow" and row["after"] == "deny" for row in changes)
    assert revised["requests"] == original["requests"]
    assert revised["reserved"] == original["reserved"]
    assert reference.RESTRICTED_OWNER_BRANCH in revised["cedar"]
    assert reference.request_changes(original, revised) == {
        "request-06": {"before": "open", "after": "no", "completions": [16, 20]}
    }


def test_reference_rejects_unreviewed_changes_and_different_native_branch():
    domain, original = baseline()
    with pytest.raises(ValueError, match="beyond the reviewed discrepancy"):
        reference.owner_reference(
            original, {16: "deny", 17: "allow", 24: "allow", 25: "allow"}, domain
        )
    original["cedar"] = "different owner branch"
    with pytest.raises(ValueError, match="expected owner-read branch"):
        reference.owner_reference(
            original, {16: "deny", 17: "deny", 24: "allow", 25: "allow"}, domain
        )


def test_label_sensitivity_preserves_the_saved_answer_and_route():
    case = {
        "expected": "open",
        "answers": {"sol_revised": "no"},
        "formal": {"sol_revised": "no"},
        "routes": {"sol_revised": "formal"},
    }
    original = {"family": {"requests": {"family/request-06": case}}}
    revised = deepcopy(original)
    changed = revised["family"]["requests"]["family/request-06"]
    changed["expected"] = "no"
    assert rescore.narrative_sensitivity(original, revised) == {
        "family/request-06": {
            "before": "open",
            "after": "no",
            "verdict": "no",
            "route": "formal",
            "formerly_correct": False,
            "revised_correct": True,
        }
    }
    changed["routes"]["sol_revised"] = "direct"
    with pytest.raises(ValueError, match="changed a saved verdict or route"):
        rescore.narrative_sensitivity(original, revised)
