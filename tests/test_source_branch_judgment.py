"""Offline branch-aware source-judgment controls."""

import copy

import pytest
from pydantic import ValidationError

from bench import source_branch_judgment as branch_review

PUBLIC = dict(
    id="branch-aware-source-control",
    policy_text=(
        "At least 35 hours satisfies the ordinary hours condition. "
        "A temporary one-week reduction below 35 hours can use a separate continuation route."
    ),
    question="Do the hours alone rule out continuation?",
    scenario="The weekly hours estimate may be below 35 or at least 35.",
)


def request(*branches):
    admitted = list(branch_review._normalize_branches(branches))
    quote = PUBLIC["policy_text"]
    catalog = [
        dict(
            citation_id="c001",
            span_sha256="1" * 64,
            source="policy_text",
            start=0,
            end=len(quote),
            quote=quote,
            context=quote,
        )
    ]
    body = dict(
        protocol=branch_review.PROTOCOL,
        stage="source_branch_judgment",
        prompt=branch_review.SOURCE_PROMPT,
        public=copy.deepcopy(PUBLIC),
        sealed_target={"fixture": "authored-offline-only"},
        citation_catalog=catalog,
        citation_catalog_sha256=branch_review.catalog_identity(PUBLIC, catalog),
        admitted_branches=admitted,
        schema=branch_review.SourceJudgment.model_json_schema(),
    )
    return branch_review._seal(body)


def citation(req):
    return req["citation_catalog"][0]["citation_id"]


def branch(
    req,
    name,
    answer,
    route,
    *,
    policy_scope="licensed",
    qualification=None,
):
    return dict(
        branch=name,
        supported_route=route,
        factor_only_answer=answer,
        policy_scope=policy_scope,
        reason=f"Authored offline rationale for {name} via {route}.",
        unresolved_source_qualification=qualification,
        evidence_ids=[citation(req)],
    )


def reply(req, branches):
    return dict(
        source_request_sha256=req["request_sha256"],
        citation_catalog_sha256=req["citation_catalog_sha256"],
        branches=branches,
    )


def test_two_no_branches_with_different_routes_retain_no():
    req = request("below35", "atleast35")
    raw = reply(
        req,
        [
            branch(req, "below35", "no", "temporary_continuation"),
            branch(req, "atleast35", "no", "ordinary_minimum"),
        ],
    )
    result = branch_review.assess_judgment(req, raw)
    assert result["status"] == "determined"
    assert result["factor_only_answer"] == "no"
    assert [row["supported_route"] for row in result["branches"]] == [
        "temporary_continuation",
        "ordinary_minimum",
    ]


def test_mixed_yes_no_branches_are_fact_undetermined_not_source_uncertain():
    req = request("below35", "atleast35")
    raw = reply(
        req,
        [
            branch(req, "below35", "yes", "ordinary_failure"),
            branch(req, "atleast35", "no", "ordinary_minimum"),
        ],
    )
    result = branch_review.assess_judgment(req, raw)
    assert result["status"] == "fact_undetermined"
    assert result["factor_only_answer"] is None
    assert all(row["policy_scope"] == "licensed" for row in result["branches"])


def test_unresolved_policy_branch_stays_source_unresolved_even_when_answers_agree():
    req = request("below35", "atleast35")
    raw = reply(
        req,
        [
            branch(
                req,
                "below35",
                "no",
                "temporary_continuation_candidate",
                policy_scope="unresolved",
                qualification="The source scope of the temporary route is unresolved.",
            ),
            branch(req, "atleast35", "no", "ordinary_minimum"),
        ],
    )
    result = branch_review.assess_judgment(req, raw)
    assert result["status"] == "source_unresolved"
    assert result["factor_only_answer"] is None


def test_missing_branch_fails():
    req = request("below35", "atleast35")
    raw = reply(req, [branch(req, "below35", "no", "temporary_continuation")])
    with pytest.raises(ValueError, match="branch coverage mismatch"):
        branch_review.assess_judgment(req, raw)


def test_duplicate_branch_fails():
    req = request("below35")
    row = branch(req, "below35", "no", "temporary_continuation")
    with pytest.raises(ValueError, match="duplicate threshold branch"):
        branch_review.assess_judgment(req, reply(req, [row, copy.deepcopy(row)]))


def test_foreign_branch_fails():
    req = request("below35")
    raw = reply(req, [branch(req, "atleast35", "no", "ordinary_minimum")])
    with pytest.raises(ValueError, match="branch coverage mismatch"):
        branch_review.assess_judgment(req, raw)


def test_exact_measurement_request_requires_only_its_admitted_branch():
    req = request("atleast35")
    raw = reply(req, [branch(req, "atleast35", "no", "ordinary_minimum")])
    result = branch_review.assess_judgment(req, raw)
    assert result["status"] == "determined"
    assert result["admitted_branches"] == ["atleast35"]
    assert result["factor_only_answer"] == "no"


def test_policy_scope_and_source_qualification_are_consistent():
    req = request("below35")
    licensed = branch(req, "below35", "no", "temporary_continuation")
    with pytest.raises(ValidationError, match="licensed branch"):
        branch_review.assess_judgment(
            req,
            reply(req, [dict(licensed, unresolved_source_qualification="should not remain")]),
        )
    unresolved = dict(licensed, policy_scope="unresolved")
    with pytest.raises(ValidationError, match="unresolved branch requires"):
        branch_review.assess_judgment(req, reply(req, [unresolved]))


def test_request_and_catalog_bindings_remain_exact():
    req = request("below35")
    raw = reply(req, [branch(req, "below35", "no", "temporary_continuation")])
    for field in ("source_request_sha256", "citation_catalog_sha256"):
        changed = copy.deepcopy(raw)
        changed[field] = "0" * 64
        with pytest.raises(ValueError):
            branch_review.assess_judgment(req, changed)


def test_shortened_request_hash_is_rejected_without_repair():
    req = request("below35")
    raw = reply(req, [branch(req, "below35", "no", "temporary_continuation")])
    raw["source_request_sha256"] = raw["source_request_sha256"][:-2]
    with pytest.raises(ValidationError):
        branch_review.assess_judgment(req, raw)


def test_request_tampering_and_noncanonical_branch_order_fail():
    req = request("below35", "atleast35")
    tampered = copy.deepcopy(req)
    tampered["prompt"] += " changed"
    with pytest.raises(ValueError, match="binding changed"):
        branch_review.assess_judgment(
            tampered,
            reply(req, [
                branch(req, "below35", "no", "temporary_continuation"),
                branch(req, "atleast35", "no", "ordinary_minimum"),
            ]),
        )
    reordered = copy.deepcopy(req)
    reordered["admitted_branches"] = ["atleast35", "below35"]
    reordered = branch_review._seal({k: v for k, v in reordered.items() if k != "request_sha256"})
    with pytest.raises(ValueError, match="not canonical"):
        branch_review.assess_judgment(
            reordered,
            reply(reordered, [
                branch(reordered, "below35", "no", "temporary_continuation"),
                branch(reordered, "atleast35", "no", "ordinary_minimum"),
            ]),
        )


def test_foreign_or_duplicate_citations_fail():
    req = request("below35")
    raw_branch = branch(req, "below35", "no", "temporary_continuation")
    for evidence in (["c999"], [citation(req), citation(req)]):
        raw = reply(req, [dict(raw_branch, evidence_ids=evidence)])
        with pytest.raises(ValueError):
            branch_review.assess_judgment(req, raw)


def test_v3_integration_is_additive_when_solver_dependency_is_available():
    pytest.importorskip("z3")
    import test_commitment_repair_v34_controls as controls
    from bench import source_fidelity_review_v3 as v3

    before = v3.source_request(PUBLIC, controls.target(PUBLIC, mode="fact"))
    newer = branch_review.source_request(
        PUBLIC, controls.target(PUBLIC, mode="fact"), ("below35", "atleast35")
    )
    after = v3.source_request(PUBLIC, controls.target(PUBLIC, mode="fact"))
    assert after == before
    assert newer["protocol"] == branch_review.PROTOCOL
    assert newer["protocol"] != before["protocol"]
    assert newer["citation_catalog"] == before["citation_catalog"]
    assert newer["citation_catalog_sha256"] == before["citation_catalog_sha256"]
    assert newer["schema"] != before["schema"]
