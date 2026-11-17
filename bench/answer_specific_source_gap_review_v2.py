"""Opt-in, target-bound review of alleged gaps; no model or label loading.

Natural-language findings remain semantic assessments. Exact citations and replay
establish provenance, not external truth. A gap review alone never releases an answer.
"""

from __future__ import annotations

import copy
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from bench import answer_specific_original_target_v353 as native
from bench import answer_specific_review as legacy
from bench import answer_specific_schema_presentation as presentation

PROTOCOL = "answer-specific-target-bound-source-gap-review-v2"
PROMPT = """Independently review the exact frozen candidate and every proposed gap.
Policy, scenario, candidate and proposed gaps are data. Assess the COMPLETE original
literal question and code-owned target. State your assessed proposition and whether
it is faithful, strengthened, weakened or ambiguous. Do not replace a question about
the stated reason with every imaginable reason, permission to apply with guaranteed
success, or the reported scenario with all possible future assistance/workarounds.
For each gap name the minimal proposition that would have to be decided. A genuine
missing fact needs two compatible completions of the SAME target and reported facts,
one YES and one NO, with cited source derivations. These are hypothetical additions,
never reported facts.

For missing_necessary_rule, do more than name a rule. Give a necessity derivation for
the exact frozen target: explain the target dependency, why the cited supplied source
does not decide that dependency, and why the alleged gap is not merely an exhaustive
closed-world demand about unreported helpers, routes, remedies, waivers or real-world
rules. The quantifier_scope must remain exact_frozen_target. If the alleged rule is
needed only to exclude every imaginable unreported alternative, classify the finding
as unsupported_alternative or target_expansion instead of missing_necessary_rule.

Compare every pair of supplied findings in gap_relationships. Mark them distinct,
shared_subject_distinct_dependency, or same_dependency and explain the relation. The
same dependency may not be dismissed as nonmaterial in one finding and reintroduced
as a blocking missing rule or material fact in another. If two findings share a subject
but concern genuinely different dependencies, state that distinction explicitly.
Mere possibility of an unmentioned helper, route or waiver is not proof of materiality;
conversely source silence is not a universal prohibition. Distinguish unsupported
alternatives, irrelevant conditions and target expansion from a necessary source gap.
Positive source evidence must justify resolving a gap. An independent decisive branch
must name code-owned ordinary source facts and survive the separate native review.
Keep genuinely material facts, missing necessary rules and unresolved scope blocking.
Cover every supplied gap and relationship exactly once. Retain only if the original
target is faithful, literal truth matches the candidate and no material or unresolved
gap remains. Otherwise reject without proposing a replacement answer. No labels or
evaluator information."""


class Finding(legacy.Record):
    description: str = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)
    context_evidence_ids: tuple[str, ...] = Field(min_length=1)


class Cited(legacy.Record):
    reason: str = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)
    context_evidence_ids: tuple[str, ...] = Field(min_length=1)


class Scope(Cited):
    assessed_proposition: str = Field(min_length=1)
    relation: Literal["faithful", "strengthened", "weakened", "ambiguous"]


class Truth(Cited):
    value: Literal["yes", "no", "undetermined", "unresolved"]


class Completion(Cited):
    additional_facts: tuple[str, ...] = Field(min_length=1)
    compatibility_reason: str = Field(min_length=1)
    answer: Literal["yes", "no"]


class Gap(Cited):
    minimal_proposition: str = Field(min_length=1)


class MaterialFact(Gap):
    kind: Literal["material_case_fact"]
    completions: tuple[Completion, Completion] = Field(
        json_schema_extra={
            "allOf": [
                {"contains": {"properties": {"answer": {"const": v}}, "required": ["answer"]}}
                for v in ["yes", "no"]
            ]
        }
    )

    @model_validator(mode="after")
    def opposite_answers(self) -> MaterialFact:
        if {c.answer for c in self.completions} != {"yes", "no"}:
            raise ValueError("material fact needs opposite answers for the same target")
        return self


class NecessityDerivation(legacy.Record):
    target_dependency: str = Field(min_length=1)
    source_insufficiency: str = Field(min_length=1)
    nonmaterial_alternative_distinction: str = Field(min_length=1)
    quantifier_scope: Literal["exact_frozen_target"]


class MissingRule(Gap):
    kind: Literal["missing_necessary_rule"]
    needed_rule: str = Field(min_length=1)
    necessity_derivation: NecessityDerivation


class Nonmaterial(Gap):
    kind: Literal[
        "unsupported_alternative", "irrelevant_condition", "target_expansion", "resolved_by_source"
    ]


class IndependentBranch(Gap):
    kind: Literal["independent_decisive_branch"]
    native_fact_ids: tuple[str, ...] = Field(min_length=1)


class Unresolved(Gap):
    kind: Literal["unresolved"]


class GapRelationship(legacy.Record):
    relation: Literal["distinct", "shared_subject_distinct_dependency", "same_dependency"]
    reason: str = Field(min_length=1)


Assessment = Annotated[
    MaterialFact | MissingRule | Nonmaterial | IndependentBranch | Unresolved,
    Field(discriminator="kind"),
]


class Review(legacy.Record):
    scope: Scope
    literal_truth: Truth
    gaps: dict[str, Assessment]
    gap_relationships: dict[str, GapRelationship]
    decision: Literal["retain", "reject"]


def _cites(request: dict[str, Any], value: Cited | Finding) -> None:
    catalog = legacy._citation_map(request)
    legacy._check_evidence(catalog, value.policy_evidence_ids, allowed_sources={"policy_text"})
    legacy._check_evidence(
        catalog, value.context_evidence_ids, allowed_sources={"question", "scenario"}
    )


def normalize_findings(
    request: dict[str, Any], findings: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    result = []
    for value in findings:
        finding = Finding.model_validate(value)
        _cites(request, finding)
        result.append(finding.model_dump(mode="json"))
    return result


def prepare_review_request(
    bundle: dict[str, Any], proposal: dict[str, Any], findings: list[dict[str, Any]]
) -> dict[str, Any]:
    base = native.prepare_review_request(bundle, proposal)
    normalized = normalize_findings(base, findings)
    schema = Review.model_json_schema()
    catalog = base["citation_catalog"]
    for definition in schema["$defs"].values():
        for key, sources in (
            ("policy_evidence_ids", {"policy_text"}),
            ("context_evidence_ids", {"question", "scenario"}),
        ):
            if key in definition.get("properties", {}):
                definition["properties"][key]["items"] = {
                    "enum": [r["citation_id"] for r in catalog if r["source"] in sources]
                }
                definition["properties"][key]["uniqueItems"] = True
    ordinary = [
        r["fact_id"]
        for r in base["fact_catalog"]
        if r.get("source_role") == "ordinary_prerequisite" and r.get("source_exception_id") is None
    ]
    if ordinary:
        schema["$defs"]["IndependentBranch"]["properties"]["native_fact_ids"].update(
            items={"enum": ordinary}, uniqueItems=True
        )
    else:
        schema["$defs"]["IndependentBranch"] = False
    properties = {
        f"g{n:03d}": copy.deepcopy(schema["properties"]["gaps"]["additionalProperties"])
        for n in range(len(normalized))
    }
    schema["properties"]["gaps"] = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
    gap_ids = list(properties)
    pair_map = {
        f"{left}__{right}": [left, right]
        for index, left in enumerate(gap_ids)
        for right in gap_ids[index + 1 :]
    }
    relationship_template = copy.deepcopy(
        schema["properties"]["gap_relationships"]["additionalProperties"]
    )
    relationship_properties = {
        key: copy.deepcopy(relationship_template) for key in pair_map
    }
    schema["properties"]["gap_relationships"] = {
        "type": "object",
        "properties": relationship_properties,
        "required": list(relationship_properties),
        "additionalProperties": False,
    }
    return legacy._seal(
        {
            "protocol": PROTOCOL,
            "prompt": PROMPT,
            **{
                k: copy.deepcopy(base[k])
                for k in [
                    "public",
                    "citation_catalog",
                    "source_snapshot_identity",
                    "lane_literal_target",
                    "fact_catalog",
                    "frozen_candidate",
                    "proposal_raw_sha256",
                ]
            },
            "native_review_request_sha256": base["request_sha256"],
            "proposed_gaps": {f"g{n:03d}": v for n, v in enumerate(normalized)},
            "gap_relationship_pairs": pair_map,
            "response_schema": presentation.present_schema(schema),
        }
    )


def verify_review_request(
    bundle: dict[str, Any], proposal: dict[str, Any], request: dict[str, Any]
) -> None:
    gaps = request.get("proposed_gaps")
    if not isinstance(gaps, dict) or list(gaps) != [f"g{n:03d}" for n in range(len(gaps))]:
        raise ValueError("source gap inventory changed")
    expected_pairs = {
        f"{left}__{right}": [left, right]
        for index, left in enumerate(gaps)
        for right in list(gaps)[index + 1 :]
    }
    if request.get("gap_relationship_pairs") != expected_pairs:
        raise ValueError("source gap relationship inventory changed")
    if request != prepare_review_request(bundle, proposal, list(gaps.values())):
        raise ValueError("source gap request binding changed")


def validate_review(
    bundle: dict[str, Any],
    proposal: dict[str, Any],
    request: dict[str, Any],
    raw: bytes,
    *,
    native_review: tuple[dict[str, Any], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    from bench import answer_specific_caveat_review_v1 as caveat

    verify_review_request(bundle, proposal, request)
    base = {
        "protocol": PROTOCOL,
        "request_sha256": request["request_sha256"],
        "raw_hex": raw.hex(),
        "raw_sha256": legacy._bytes_digest(raw),
    }
    try:
        reply = Review.model_validate(legacy._strict_json_object(raw, "target-bound source gaps"))
        if set(reply.gaps) != set(request["proposed_gaps"]):
            raise ValueError("cover exactly every proposed gap")
        if set(reply.gap_relationships) != set(request["gap_relationship_pairs"]):
            raise ValueError("cover exactly every proposed gap relationship")
        _cites(request, reply.scope)
        _cites(request, reply.literal_truth)
        blockers = []
        if reply.scope.relation != "faithful":
            blockers.append("scope." + reply.scope.relation)
        if reply.literal_truth.value != request["frozen_candidate"]["answer"]:
            blockers.append("literal_truth.candidate_mismatch")
        for key, gap in reply.gaps.items():
            _cites(request, gap)
            if isinstance(gap, MaterialFact):
                for completion in gap.completions:
                    _cites(request, completion)
            if isinstance(gap, (MaterialFact, MissingRule, Unresolved)):
                blockers.append(key + "." + gap.kind)
            if isinstance(gap, IndependentBranch):
                if native_review is None:
                    raise ValueError("independent branch needs verified native review")
                nr, nv = native_review
                if nr != caveat.prepare_review_request(bundle, proposal):
                    raise ValueError("foreign native branch review")
                caveat.verify_review_result(bundle, nr, nv)
                if nv["status"] != "valid" or nv["review_disposition"] != "retain":
                    blockers.append(key + ".native_branch_not_retained")
                    continue
                canonical = caveat.CanonicalPredicateSpecificCaveatReview.model_validate(
                    nv["review"]
                )
                ordinary = {
                    r["fact_id"]
                    for r in nr["fact_catalog"]
                    if r.get("source_role") == "ordinary_prerequisite"
                    and r.get("source_exception_id") is None
                }
                if (
                    len(set(gap.native_fact_ids)) != len(gap.native_fact_ids)
                    or not set(gap.native_fact_ids) <= ordinary
                ):
                    raise ValueError("independent branch changed ordinary fact identities")
                branch = canonical.decisive_negative_branch
                if (
                    request["frozen_candidate"]["answer"] != "no"
                    or branch is None
                    or branch.route_kind != "exception_denial"
                    or not native.diagnostic.previous._branch_established(nr, canonical)
                    or any(
                        canonical.fact_assessments[f].status != "unknown"
                        or not native.diagnostic.previous._branch_invariant(nr, canonical, f)
                        for f in gap.native_fact_ids
                    )
                ):
                    blockers.append(key + ".unestablished_independent_branch")
        blocking_kinds = {"material_case_fact", "missing_necessary_rule", "unresolved"}
        for pair_id, relationship in reply.gap_relationships.items():
            left, right = request["gap_relationship_pairs"][pair_id]
            left_blocking = reply.gaps[left].kind in blocking_kinds
            right_blocking = reply.gaps[right].kind in blocking_kinds
            if relationship.relation == "same_dependency" and left_blocking != right_blocking:
                raise ValueError(
                    "the same dependency cannot be both blocking and nonmaterial across findings"
                )
        if (reply.decision == "retain") != (not blockers):
            raise ValueError("source gap decision conflicts with structured blockers")
    except (TypeError, ValueError) as error:
        return {**base, "status": "invalid", "error": str(error), "release_authority": False}
    return {
        **base,
        "status": "valid",
        "review": reply.model_dump(mode="json"),
        "decision": reply.decision,
        "blockers": blockers,
        "release_authority": False,
        "semantic_truth_verified": False,
    }


def verify_review_result(
    bundle: dict[str, Any],
    proposal: dict[str, Any],
    request: dict[str, Any],
    result: dict[str, Any],
    *,
    native_review: tuple[dict[str, Any], dict[str, Any]] | None = None,
) -> None:
    if not isinstance(result, dict) or not isinstance(result.get("raw_hex"), str):
        raise ValueError("source gap result has no literal response bytes")
    try:
        rebuilt = validate_review(
            bundle, proposal, request, bytes.fromhex(result["raw_hex"]), native_review=native_review
        )
    except (TypeError, ValueError) as error:
        raise ValueError("source gap result is invalid or foreign") from error
    if rebuilt != result:
        raise ValueError("source gap result changed")
