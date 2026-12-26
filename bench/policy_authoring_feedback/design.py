"""Frozen inputs for a two-family policy-authoring feedback feasibility study."""

from __future__ import annotations

import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ARCHIVE = REPO / "evidence/statutory-sara-s1/downloads/sara_v3.1.tar.gz"
CEDAR_FIELDS = ("member", "owner", "restricted", "suspended", "edit", "approved")

CEDAR_SOURCE = (
    "In both revisions a member may read the document, and its owner may edit it. "
    "Either grant stands on its own. Suspension denies every request, including "
    "one that qualifies for a grant. Deny a request if it has no applicable grant. "
    "The revision preserves those rules and denies requests on restricted documents "
    "unless the request has temporary approval. Temporary approval by itself grants "
    "no permission and never overrides suspension."
)
CEDAR_VOCABULARY = dict(
    zip(
        CEDAR_FIELDS,
        (
            "requester is a member",
            "requester owns the document",
            "document is restricted",
            "requester is suspended",
            "action is edit, with False meaning read",
            "this request has temporary approval",
        ),
        strict=True,
    )
)
SARA_VOCABULARY = {
    "joint_return": "taxpayer filed a joint return for the relevant calendar tax year",
    "surviving_spouse": "taxpayer qualifies as a surviving spouse for the year",
    "tax_year": "calendar year in which the taxable year begins, as an integer",
    "agi_usd": "adjusted gross income for the year in whole USD",
}
SARA_SCOPE = (
    "Use the supplied SARA 3.1 benchmark excerpt, addressing only the unadjusted "
    "section 68(b)(1)(A) band and the trigger, rather than computing the deduction. "
    "The target is true exactly when the (A) band applies and the section 68(a) "
    "limitation is triggered. A taxpayer outside the (A) band is outside this target. "
    "The test domain is calendar years 2013 through 2030 and AGI 0 through 700000 USD. Joint filing and surviving-spouse status do not both hold in this fixture."
)
CEDAR_SCOPE = (
    "Before and after are decisions for the original and revised policy respectively. "
    "The six Boolean facts vary independently."
)
WITNESS_SCOPE = {
    "cedar": {
        "heldout_group": "first three profile bits",
        "reserved_groups": ["001", "010", "100", "111"],
    },
    "sara": {
        "heldout_group": "calendar tax year",
        "development_years": [2015, 2017, 2018, 2020, 2025, 2026, 2030],
        "evaluation_years": [2014, 2016, 2019, 2022, 2024, 2027, 2029],
    },
}
METERING = {
    "model": "gpt-6-luna",
    "effort": "medium",
    "attempts_per_slot": 1,
    "timeout_seconds": 240,
    "policy_tokens": 1536,
    "case_tokens": 768,
}
# Each tuple is an operator-only record (case ID, target, public scenario, supplied facts).
CEDAR_CASES = (
    (
        "c01",
        "after",
        "Mira is a member and owns the restricted document. Her account is active and has no suspension. She requests a read without temporary approval.",
        (1, 1, 1, 0, 0, 0),
    ),
    (
        "c02",
        "after",
        "Dev is a member and owns a restricted document. Dev is not suspended and has temporary approval for this edit request.",
        (1, 1, 1, 0, 1, 1),
    ),
    (
        "c03",
        "before",
        "Jo is not a member but owns the unrestricted document. Jo is not suspended and wants to edit it. No temporary approval applies.",
        (0, 1, 0, 0, 1, 0),
    ),
    (
        "c04",
        "after",
        "Lee is a member but does not own the unrestricted document. Lee is suspended and requests a read with temporary approval.",
        (1, 0, 0, 1, 0, 1),
    ),
    (
        "c05",
        "after",
        "Sam is neither a member nor the owner of a restricted document. Sam is not suspended and has temporary approval to read it.",
        (0, 0, 1, 0, 0, 1),
    ),
    (
        "c06",
        "after",
        "Alex is a member and owns the restricted document. Alex is not suspended and requests a read. The scenario does not say whether this request has temporary approval.",
        (1, 1, 1, 0, 0, None),
    ),
)
SARA_CASES = (
    (
        "s01",
        "trigger",
        "In calendar tax year 2014, Ari filed a joint return and did not qualify as a surviving spouse. Ari's adjusted gross income was 300,000 USD.",
        {"tax_year": 2014, "joint_return": True, "surviving_spouse": False, "agi_usd": 300000},
    ),
    (
        "s02",
        "trigger",
        "In calendar tax year 2016, Noa qualified as a surviving spouse and did not file a joint return. Noa's adjusted gross income was 300,040 USD.",
        {"tax_year": 2016, "joint_return": False, "surviving_spouse": True, "agi_usd": 300040},
    ),
    (
        "s03",
        "trigger",
        "For calendar tax year 2019, Toni filed jointly, did not qualify as a surviving spouse, and had adjusted gross income of 412,000 USD.",
        {"tax_year": 2019, "joint_return": True, "surviving_spouse": False, "agi_usd": 412000},
    ),
    (
        "s04",
        "trigger",
        "For calendar tax year 2024, Robin was a surviving spouse, did not file a joint return, and had adjusted gross income of 378,000 USD.",
        {"tax_year": 2024, "joint_return": False, "surviving_spouse": True, "agi_usd": 378000},
    ),
    (
        "s05",
        "trigger",
        "In calendar tax year 2027, Quinn neither filed a joint return nor qualified as a surviving spouse. Quinn's adjusted gross income was 500,000 USD.",
        {"tax_year": 2027, "joint_return": False, "surviving_spouse": False, "agi_usd": 500000},
    ),
    (
        "s06",
        "trigger",
        "In calendar tax year 2029, Taylor filed a joint return and was not a surviving spouse. Taylor reported 19,400 USD in itemized deductions. The scenario gives no adjusted gross income.",
        {"tax_year": 2029, "joint_return": True, "surviving_spouse": False},
    ),
)


def policy_inputs():
    with tarfile.open(ARCHIVE) as archive:
        raw = archive.extractfile("sara_v3.1/statutes/source/section68").read().decode()
    return {
        "cedar": {
            "source": CEDAR_SOURCE,
            "scope": CEDAR_SCOPE,
            "vocabulary": CEDAR_VOCABULARY,
            "decisions": ["before", "after"],
        },
        "sara": {
            "source": raw,
            "scope": SARA_SCOPE,
            "vocabulary": SARA_VOCABULARY,
            "decisions": ["trigger"],
        },
    }


def evaluation_cases():
    cedar = {
        case: {
            "family": "cedar",
            "target": target,
            "scenario": scenario,
            "facts": {
                key: bool(bit)
                for key, bit in zip(CEDAR_FIELDS, row, strict=True)
                if bit is not None
            },
        }
        for case, target, scenario, row in CEDAR_CASES
    }
    sara = {
        case: {"family": "sara", "target": target, "scenario": scenario, "facts": facts}
        for case, target, scenario, facts in SARA_CASES
    }
    return cedar | sara
