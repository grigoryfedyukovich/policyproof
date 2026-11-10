"""Regression controls for the V3.2 source-policy qualification boundary.

The two public fixtures reproduce the relevant ConditionalQA source text. These
controls validate mechanics and source/target shape; they do not rescore the old
model responses or establish current publication authority for the quoted pages.
"""

import copy
import json

import pytest

from bench import answer_specific_challenge_v32 as C
from bench import answer_specific_counterexample_v32 as F
from bench import answer_specific_policy_qualification_v32 as Q
from bench import answer_specific_reference_v3 as T

PENSION = {
    "id": "train-1080",
    "scenario": (
        "I pay a net annual contribution of £3,000 to my personal pension plan and my husband "
        "pays a further net annual contribution of £1000 into my plan. My annual income is "
        "£120,000 and classified as a high rated taxpayer."
    ),
    "question": "Can i claim tax relief ?",
    "policy_text": "\n".join(
        [
            "<p>Your private pension contributions are tax-free up to certain limits.</p>",
            "<p>You usually pay tax if savings in your pension pots go above:</p>",
            "<li>£40,000 a year - check your ‘annual allowance’</li>",
            "<p>You can get tax relief on private pension contributions worth up to 100% of your annual earnings.</p>",
            "<p>You may be able to claim tax relief on pension contributions if:</p>",
            "<li>you pay Income Tax at a rate above 20% and your pension provider claims the first 20% for you (relief at source)</li>",
            "<p>You can claim additional tax relief on your Self Assessment tax return for money you put into a private pension of:</p>",
            "<li>20% up to the amount of any income you have paid 40% tax on</li>",
            "<li>25% up to the amount of any income you have paid 45% tax on</li>",
        ]
    ),
}

GRIEVANCE = {
    "id": "train-779",
    "scenario": (
        "I am an employee at a catering services firm in Birmingham, and have lodged a grievance "
        "with my employer with the help of my trade union representative. We have been verbally "
        'assured by the company\'s HR manager that they "follow the Acas Code of Practice".'
    ),
    "question": "Is the company in fact obliged to follow the Acas Code of Practice?",
    "policy_text": (
        "<p>The Acas Code of Practice isn’t legally binding. However, an employment tribunal can "
        "reduce or increase any money awarded in a case by up to 25% if the code hasn’t been "
        "followed.</p>"
    ),
}


def raw(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def cite(request, source):
    return next(
        row["citation_id"] for row in request["citation_catalog"] if row["source"] == source
    )


def span(public, source, quote=None):
    quote = public[source] if quote is None else quote
    return {"source": source, "start": public[source].index(quote), "quote": quote}


def atom(name, value):
    return {"atom_id": name, "value": value}


def bind_target(public, target, *, limitations=()):
    request = T.prepare_target_request(public, protocol=T.TARGET_PROTOCOL_V2)
    response = {
        "target": {
            **target,
            "question_evidence_ids": [cite(request, "question")],
            "context_evidence_ids": [cite(request, "scenario")],
        },
        "source_justification": "Literal YES preserves the complete question rather than one route.",
        "policy_evidence_ids": [cite(request, "policy_text")],
        "limitations": list(limitations),
    }
    bound = T.validate_target_qualification(request, raw(response))
    assert bound["status"] == "valid", bound
    return request, bound


def pension_target():
    return {
        "yes_means": (
            "The questioner can claim at least some tax relief in the described private-pension "
            "contribution situation."
        ),
        "answer_mode": "eligibility",
        "quantifier": "individual",
        "time": "For the contributions and tax position described",
        "scope": (
            "Tax relief available to the questioner in the described situation, including her own "
            "and her husband's payments into her pension plan"
        ),
        "explicit_conditions": [],
    }


def pension_policy(target):
    public = PENSION
    return {
        "target": target,
        "case_facts": [
            {
                "fact_id": "questioner_contributed",
                "description": "The questioner put £3,000 into her personal pension.",
                "policy_spans": [
                    span(public, "policy_text", "money you put into a private pension")
                ],
                "observed_value": True,
                "observation_spans": [
                    span(
                        public,
                        "scenario",
                        "I pay a net annual contribution of £3,000 to my personal pension plan",
                    )
                ],
            },
            {
                "fact_id": "higher_rate_taxpayer",
                "description": "The questioner reports being a higher-rate taxpayer.",
                "policy_spans": [span(public, "policy_text", "Income Tax at a rate above 20%")],
                "observed_value": True,
                "observation_spans": [
                    span(public, "scenario", "classified as a high rated taxpayer")
                ],
            },
            {
                "fact_id": "own_payment_within_earnings",
                "description": "The £3,000 own contribution is within £120,000 annual earnings.",
                "policy_spans": [span(public, "policy_text", "up to 100% of your annual earnings")],
                "observed_value": True,
                "observation_spans": [span(public, "scenario")],
            },
            {
                "fact_id": "husband_contributed",
                "description": "The husband also paid £1,000 into the questioner's plan.",
                "policy_spans": [span(public, "policy_text", "private pension contributions")],
                "observed_value": True,
                "observation_spans": [
                    span(
                        public,
                        "scenario",
                        "my husband pays a further net annual contribution of £1000 into my plan",
                    )
                ],
            },
        ],
        "rules": [
            {
                "rule_id": "own_higher_rate_relief",
                "premises": [
                    atom("questioner_contributed", True),
                    atom("higher_rate_taxpayer", True),
                    atom("own_payment_within_earnings", True),
                ],
                "conclusion": atom(F.GOAL, True),
                "policy_spans": [
                    span(
                        public,
                        "policy_text",
                        "You can claim additional tax relief on your Self Assessment tax return for money you put into a private pension",
                    ),
                    span(
                        public,
                        "policy_text",
                        "20% up to the amount of any income you have paid 40% tax on",
                    ),
                ],
            }
        ],
    }


def test_pension_full_literal_target_qualifies_without_annual_allowance_condition():
    request, bound = bind_target(
        PENSION,
        pension_target(),
        limitations=(
            "The supplied excerpts do not separately establish the tax-relief treatment of the "
            "husband's £1,000 payment; YES means at least some relief in the described situation, "
            "not relief on every payment.",
        ),
    )
    contract = F.freeze_policy(PENSION, pension_policy(bound["target"]))
    qualification = Q.qualify_policy(
        request,
        bound,
        contract,
        {
            "contrast_probes": [
                {
                    "probe_id": "own_payment_yes",
                    "expected_literal_yes": True,
                    "rationale": "The observed own contribution and higher-rate status support a YES route.",
                    "evidence_ids": [cite(request, "policy_text")],
                    "completion": {"assignments": [], "rule_ids": ["own_higher_rate_relief"]},
                }
            ]
        },
    )
    assert qualification["status"] == "qualified", qualification
    assert qualification["counterexample_authority"]
    assert bound["target"]["explicit_conditions"] == []
    assert "annual allowance" not in json.dumps(contract["spec"]["target"]).lower()
    assert not any(rule["conclusion"] == atom(F.GOAL, False) for rule in contract["spec"]["rules"])
    Q.require_counterexample_authority(qualification, request, bound, contract)


def test_pension_old_narrowed_target_cannot_be_qualified_against_full_literal_question():
    request, bound = bind_target(PENSION, pension_target())
    narrowed = copy.deepcopy(bound["target"])
    narrowed["yes_means"] = (
        "The questioner can claim additional higher-rate relief on her own payment."
    )
    narrowed["scope"] = "Additional higher-rate relief on the questioner's own contribution"
    narrowed["explicit_conditions"] = ["The contribution is within the annual allowance"]
    contract = F.freeze_policy(PENSION, pension_policy(narrowed))
    qualification = Q.qualify_policy(
        request,
        bound,
        contract,
        {
            "contrast_probes": [
                {
                    "probe_id": "old_target_probe",
                    "expected_literal_yes": True,
                    "rationale": "This probe is never evaluated because target identity fails first.",
                    "evidence_ids": [cite(request, "policy_text")],
                    "completion": {"assignments": [], "rule_ids": ["own_higher_rate_relief"]},
                }
            ]
        },
    )
    assert qualification["status"] == "rejected"
    assert qualification["reasons"] == ["policy_target_differs_from_qualified_literal_target"]
    assert qualification["probe_results"] == []
    with pytest.raises(ValueError, match="not qualified for counterexample authority"):
        Q.require_counterexample_authority(qualification, request, bound, contract)


def grievance_target():
    return {
        "yes_means": "The company is obliged to follow the Acas Code of Practice in this grievance.",
        "answer_mode": "obligation",
        "quantifier": "individual",
        "time": "For the grievance described",
        "scope": "Any applicable basis for the company's obligation in the described grievance",
        "explicit_conditions": [],
    }


def test_grievance_current_excerpt_is_explicitly_unqualified_for_broad_counterexample_authority():
    request, bound = bind_target(
        GRIEVANCE,
        grievance_target(),
        limitations=(
            "The supplied excerpt addresses the Code's own legal force, not every possible source "
            "of a company obligation such as contractual incorporation.",
        ),
    )
    # Correctly represent only what the supplied excerpt says. It does not justify
    # the old unconditional literal_yes=false edge for the broader company-obligation target.
    contract = F.freeze_policy(
        GRIEVANCE,
        {
            "target": bound["target"],
            "derived_facts": [
                {
                    "fact_id": "code_legally_binding",
                    "description": "The Acas Code itself is legally binding.",
                }
            ],
            "rules": [
                {
                    "rule_id": "code_not_legally_binding",
                    "premises": [],
                    "conclusion": atom("code_legally_binding", False),
                    "policy_spans": [
                        span(
                            GRIEVANCE,
                            "policy_text",
                            "The Acas Code of Practice isn’t legally binding",
                        )
                    ],
                }
            ],
        },
    )
    qualification = Q.qualify_policy(
        request,
        bound,
        contract,
        {
            "scope_limitations": [
                {
                    "limitation_id": "contractual_basis_uncovered",
                    "description": (
                        "The frozen source does not establish whether contractual incorporation "
                        "could independently oblige this employer to follow the Code."
                    ),
                    "evidence_ids": [cite(request, "question"), cite(request, "policy_text")],
                }
            ]
        },
    )
    assert qualification["status"] == "rejected"
    assert qualification["reasons"] == ["unresolved_source_scope"]
    assert not qualification["counterexample_authority"]
    assert not any(rule["conclusion"]["atom_id"] == F.GOAL for rule in contract["spec"]["rules"])


def test_grievance_contrast_probe_detects_a_blanket_no_that_erases_contractual_route():
    public = {
        "id": "synthetic-grievance-contract",
        "scenario": "Whether the procedure was incorporated into the contract is not reported.",
        "question": "Is the company obliged to follow the Code?",
        "policy_text": (
            "The Code itself is not legally binding. A contract incorporating the Code makes the "
            "procedure contractually binding on the company."
        ),
    }
    target = {
        "yes_means": "The company is obliged to follow the Code.",
        "answer_mode": "obligation",
        "quantifier": "individual",
        "time": "Now",
        "scope": "Any applicable basis for the company's obligation",
        "explicit_conditions": [],
    }
    request, bound = bind_target(public, target)
    spec = {
        "target": bound["target"],
        "case_facts": [
            {
                "fact_id": "incorporated",
                "description": "The contract incorporates the Code.",
                "policy_spans": [span(public, "policy_text", "contract incorporating the Code")],
            }
        ],
        "rules": [
            {
                "rule_id": "contractual_obligation",
                "premises": [atom("incorporated", True)],
                "conclusion": atom(F.GOAL, True),
                "policy_spans": [
                    span(
                        public,
                        "policy_text",
                        "A contract incorporating the Code makes the procedure contractually binding on the company.",
                    )
                ],
            },
            {
                "rule_id": "blanket_no",
                "premises": [],
                "conclusion": atom(F.GOAL, False),
                "policy_spans": [
                    span(public, "policy_text", "The Code itself is not legally binding")
                ],
            },
        ],
    }
    contract = F.freeze_policy(public, spec)
    probe = {
        "contrast_probes": [
            {
                "probe_id": "incorporated_yes",
                "expected_literal_yes": True,
                "rationale": "Contractual incorporation must remain an expressible YES world.",
                "evidence_ids": [cite(request, "policy_text")],
                "completion": {
                    "assignments": [atom("incorporated", True)],
                    "rule_ids": ["contractual_obligation"],
                },
            }
        ]
    }
    qualification = Q.qualify_policy(request, bound, contract, probe)
    assert qualification["status"] == "rejected"
    assert qualification["reasons"] == ["required_contrast_not_expressible"]
    checked = qualification["probe_results"][0]["checker"]
    assert checked["reason"] == "completion_conflicts_with_frozen_policy"

    repaired = copy.deepcopy(spec)
    repaired["rules"] = [rule for rule in repaired["rules"] if rule["rule_id"] != "blanket_no"]
    contract2 = F.freeze_policy(public, repaired)
    qualification2 = Q.qualify_policy(request, bound, contract2, probe)
    assert qualification2["status"] == "qualified", qualification2
    assert qualification2["probe_results"][0]["status"] == "expressible"
    Q.verify_policy_qualification(qualification2, request, bound, contract2)


def test_target_prompt_preserves_broad_payment_route_and_legal_basis_scope():
    prompt = " ".join(T.TARGET_PROMPT_V2.split())
    assert "one payment" in prompt
    assert "one possible legal basis" in prompt
    assert "record the uncovered part in limitations" in prompt


def literal_answer_reply(bundle):
    req = bundle["request"]
    return {
        "answer": "yes",
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "An own-contribution relief route is available.",
                "evidence_ids": [cite(req, "policy_text")],
            },
            {
                "kind": "observed_fact",
                "claim": "The questioner reports own contributions and higher-rate status.",
                "evidence_ids": [cite(req, "scenario")],
            },
        ],
        "decisive_ground_indices": [0, 1],
        "rationale": "A source-supported route supports at least some relief, not every payment.",
        "uncertainties": [],
    }


def test_literal_answer_owns_no_target_fields_and_needs_no_source_graph():
    target_request, target = bind_target(PENSION, pension_target())
    bundle = Q.prepare_answer_bundle(target_request, target)
    value = literal_answer_reply(bundle)
    data = raw(value)
    result = Q.validate_answer(bundle, data)
    assert result["status"] == "valid", result
    assert not result["graph_required"]
    assert result["request_sha256"] == bundle["request"]["request_sha256"]
    assert result["native_parent"]["raw_sha256"] == T.previous._bytes_digest(data)
    interpretation = result["native_parent"]["proposal"]["interpretation"]
    for field in ("yes_means", "answer_mode", "quantifier", "time", "scope", "explicit_conditions"):
        assert interpretation[field] == target["target"][field]
    assert "interpretation" not in bundle["request"]["response_schema"]["properties"]


def test_literal_answer_cannot_reauthor_or_narrow_the_target_in_its_wire():
    req, target = bind_target(PENSION, pension_target())
    bundle = Q.prepare_answer_bundle(req, target)
    value = literal_answer_reply(bundle)
    value["interpretation"] = {"yes_means": "Only her own additional higher-rate relief."}
    assert Q.validate_answer(bundle, raw(value))["status"] == "invalid"
    value = literal_answer_reply(bundle)
    value["grounds"][1]["evidence_ids"] = [cite(bundle["request"], "policy_text")]
    assert Q.validate_answer(bundle, raw(value))["status"] == "invalid"


def test_literal_answer_target_reaches_the_production_counterexample_checker_exactly():
    req, target = bind_target(PENSION, pension_target())
    bundle = Q.prepare_answer_bundle(req, target)
    result = Q.validate_answer(bundle, raw(literal_answer_reply(bundle)))
    contract = F.freeze_policy(PENSION, pension_policy(target["target"]))
    creq = C.prepare_challenge(bundle["base_proposal_request"], result["native_parent"], contract)
    validation = C.validate_challenge(creq, raw({"issues": [], "uncertainty_assessments": {}}))
    assert validation["status"] == "valid"
    assert (
        C.reduce_answer(result["native_parent"], validation, request=creq)["empirical_answer"]
        == "yes"
    )
    assert F.target_interpretation(contract) == {
        field: result["native_parent"]["proposal"]["interpretation"][field]
        for field in (
            "yes_means",
            "answer_mode",
            "quantifier",
            "time",
            "scope",
            "explicit_conditions",
        )
    }


def test_rejected_counterexample_authority_does_not_prevent_an_ordinary_answer():
    req, target = bind_target(PENSION, pension_target())
    contract = F.freeze_policy(PENSION, pension_policy(target["target"]))
    qualification = Q.qualify_policy(
        req,
        target,
        contract,
        {
            "scope_limitations": [
                {
                    "limitation_id": "uncovered",
                    "description": "A source basis remains unqualified.",
                    "evidence_ids": [cite(req, "policy_text")],
                }
            ]
        },
    )
    assert not qualification["counterexample_authority"]
    bundle = Q.prepare_answer_bundle(req, target)
    assert (
        Q.validate_answer(bundle, raw(literal_answer_reply(bundle)))["native_parent"]["proposal"][
            "answer"
        ]
        == "yes"
    )
    changed = copy.deepcopy(bundle)
    changed["request"]["literal_target"]["scope"] = "Only one payment"
    with pytest.raises(ValueError, match="reconstruction"):
        Q.validate_answer(changed, raw(literal_answer_reply(bundle)))


def test_qualification_evidence_is_source_domain_checked_and_sealed():
    request, bound = bind_target(PENSION, pension_target())
    contract = F.freeze_policy(PENSION, pension_policy(bound["target"]))
    bad = {
        "scope_limitations": [
            {
                "limitation_id": "bad",
                "description": "Bad evidence handle.",
                "evidence_ids": ["not-a-citation"],
            }
        ]
    }
    with pytest.raises(ValueError):
        Q.qualify_policy(request, bound, contract, bad)

    good = Q.qualify_policy(
        request,
        bound,
        contract,
        {
            "contrast_probes": [
                {
                    "probe_id": "own_payment_yes",
                    "expected_literal_yes": True,
                    "rationale": "Observed own-payment facts support the source-qualified YES route.",
                    "evidence_ids": [cite(request, "policy_text")],
                    "completion": {"assignments": [], "rule_ids": ["own_higher_rate_relief"]},
                }
            ]
        },
    )
    changed = copy.deepcopy(good)
    changed["counterexample_authority"] = False
    with pytest.raises(ValueError, match="invalid V3.2 policy qualification"):
        Q.verify_policy_qualification(changed, request, bound, contract)
