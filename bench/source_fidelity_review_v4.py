"""Source-review accountability bound to a frozen source-condition contract.

V4 is additive.  V3 packets retain their historical schema and meaning.  This
successor requires each reported defect/concern to identify the frozen target
part/mode and affected included commitment, and to point either to an executable
source-condition control or an explicitly unresolved interpretation.
"""

from __future__ import annotations

import copy

from pydantic import Field, model_validator

from bench import source_condition_contract as contracts
from bench import source_fidelity_review_v3 as previous

Record, digest = previous.Record, previous.digest
PROTOCOL = "source-fidelity-retrospective-review-v4"
JUDGMENT_SCOPES = previous.JUDGMENT_SCOPES
SOURCE_PROMPT = previous.SOURCE_PROMPT
COMPARE_PROMPT = (
    previous.COMPARE_PROMPT
    + """
The request also contains a source_condition_contract frozen before repair.
For every finding, name the exact frozen target_part_id and target_mode and the
affected included commitment. For every interpretation concern, name the fixed
target part/mode and any affected included commitments when applicable. Link each
record to an executable source-condition/world test, or explicitly to a
pre-recorded unresolved source interpretation. Cited prose cannot discharge a
failed executable source condition.
An undecided current scenario does not excuse a defective universal included
commitment. Do not revise or reinterpret the frozen contract in this response;
a disputed source contract requires a separately versioned source adjudication."""
)


class Finding(previous.Finding):
    target_part_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    target_mode: contracts.TargetMode
    affected_commitment_ids: tuple[str, ...] = Field(min_length=1)
    source_condition_ids: tuple[str, ...] = ()
    unresolved_interpretation_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def source_accountability(self):
        if not self.source_condition_ids and not self.unresolved_interpretation_ids:
            raise ValueError(
                "finding needs an executable source condition or unresolved interpretation"
            )
        return self


class InterpretationConcern(previous.InterpretationConcern):
    target_part_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    target_mode: contracts.TargetMode
    # A pure target-interpretation concern need not accuse an included rule.
    # Findings that claim a concrete commitment defect remain stricter below.
    affected_commitment_ids: tuple[str, ...] = ()
    source_condition_ids: tuple[str, ...] = ()
    unresolved_interpretation_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def source_accountability(self):
        if not self.source_condition_ids and not self.unresolved_interpretation_ids:
            raise ValueError(
                "concern needs an executable source condition or unresolved interpretation"
            )
        return self


class Recommendation(previous.Recommendation):
    source_translation_findings: tuple[Finding, ...] = ()
    interpretation_concerns: tuple[InterpretationConcern, ...] = ()


def source_request(public, sealed_target):
    # Source inventory remains exactly V3 so a contract and review share one
    # deterministic citation catalog and one source-request identity.
    return previous.source_request(public, sealed_target)


def validate_inventory(source, raw):
    return previous.validate_inventory(source, raw)


def _contract_catalog(sealed):
    draft = contracts.DraftContract.model_validate(sealed["contract"])
    return dict(
        target_parts={part.part_id: part.mode for part in draft.target_parts},
        commitment_ids=contracts.commitment_ids(sealed),
        source_condition_ids=contracts.condition_ids(sealed),
        unresolved_interpretation_ids=contracts.unresolved_ids(sealed),
    )


def comparison_bundle(
    source,
    inventory_raw=None,
    *,
    candidate,
    certificate,
    observations,
    current_revocations,
    source_contract,
    source_contract_parent,
    proof_support=None,
):
    contract_parent = contracts._formula(source_contract_parent)
    contracts.verify_contract(
        source["public"], source["sealed_target"], contract_parent, source, source_contract
    )
    bundle = previous.comparison_bundle(
        source,
        inventory_raw,
        candidate=candidate,
        certificate=certificate,
        observations=observations,
        current_revocations=current_revocations,
        proof_support=proof_support,
    )
    request = copy.deepcopy(bundle["request"])
    request.pop("request_sha256")
    request.update(
        protocol=PROTOCOL,
        prompt=COMPARE_PROMPT,
        source_condition_contract=copy.deepcopy(source_contract),
        source_condition_parent=contract_parent,
        source_condition_catalog=_contract_catalog(source_contract),
        schema=Recommendation.model_json_schema(),
    )
    request = previous.previous._seal(request)
    operator = copy.deepcopy(bundle["operator_status"])
    operator.update(
        source_contract_sha256=source_contract["sha256"],
        source_contract_is_fallible_hypothesis=True,
    )
    return dict(request=request, operator_status=operator)


def _verify_comparison(request):
    body = {key: value for key, value in request.items() if key != "request_sha256"}
    if digest(body) != request["request_sha256"] or request["protocol"] != PROTOCOL:
        raise ValueError("comparison request binding changed")
    source = source_request(request["public"], request["sealed_target"])
    contracts.verify_contract(
        request["public"],
        request["sealed_target"],
        request["source_condition_parent"],
        source,
        request["source_condition_contract"],
    )
    if request["source_condition_catalog"] != _contract_catalog(
        request["source_condition_contract"]
    ):
        raise ValueError("source-condition catalog changed")
    if request["prompt"] != COMPARE_PROMPT or request["schema"] != Recommendation.model_json_schema():
        raise ValueError("comparison prompt or schema changed")

    legacy = copy.deepcopy(body)
    for key in (
        "source_condition_contract",
        "source_condition_parent",
        "source_condition_catalog",
    ):
        legacy.pop(key)
    legacy.update(
        protocol=previous.PROTOCOL,
        prompt=previous.COMPARE_PROMPT,
        schema=previous.Recommendation.model_json_schema(),
    )
    previous._verify_comparison(previous.previous._seal(legacy))


def _accountability(request, reply):
    catalog = request["source_condition_catalog"]
    target_parts = catalog["target_parts"]
    commitments = set(catalog["commitment_ids"])
    conditions = set(catalog["source_condition_ids"])
    unresolved = set(catalog["unresolved_interpretation_ids"])
    records = (*reply.source_translation_findings, *reply.interpretation_concerns)
    for record in records:
        if target_parts.get(record.target_part_id) != record.target_mode:
            raise ValueError("finding/concern target part or fixed modality changed")
        if len(record.affected_commitment_ids) != len(set(record.affected_commitment_ids)):
            raise ValueError("duplicate affected commitment identity")
        if not set(record.affected_commitment_ids) <= commitments:
            raise ValueError("unknown affected included commitment")
        if len(record.source_condition_ids) != len(set(record.source_condition_ids)):
            raise ValueError("duplicate source-condition identity")
        if len(record.unresolved_interpretation_ids) != len(
            set(record.unresolved_interpretation_ids)
        ):
            raise ValueError("duplicate unresolved-interpretation identity")
        if not set(record.source_condition_ids) <= conditions:
            raise ValueError("unknown source-condition identity")
        if not set(record.unresolved_interpretation_ids) <= unresolved:
            raise ValueError("unknown unresolved source interpretation")
        # An included commitment named as defective cannot be dismissed merely
        # because the present scenario is undecided.
        if isinstance(record, Finding) and "included_commitment_fidelity" not in record.scopes:
            raise ValueError("a commitment defect must affect included_commitment_fidelity")


def assess_recommendation(request, raw):
    _verify_comparison(request)
    reply = Recommendation.model_validate(raw)
    if reply.comparison_request_sha256 != request["request_sha256"]:
        raise ValueError("recommendation belongs to a different comparison request")
    previous._catalog_binding(request, reply)
    records = (*reply.source_translation_findings, *reply.interpretation_concerns)
    if any(record.component_id not in request["component_catalog"] for record in records):
        raise ValueError("unknown candidate component identity")
    previous.previous._evidence(request["citation_catalog"], records)
    previous.previous._evidence(
        request["citation_catalog"], [getattr(reply, scope) for scope in JUDGMENT_SCOPES]
    )
    _accountability(request, reply)
    previous._judgment_consistency(reply)
    return dict(
        publication_authority="none",
        semantic_truth_verified=False,
        source_contract_sha256=request["source_condition_contract"]["sha256"],
        recommend_suspend=reply.recommend_suspend,
        scenario_derivation=reply.scenario_derivation.status,
        included_commitment_fidelity=reply.included_commitment_fidelity.status,
        source_mismatch_count=len(reply.source_translation_findings),
        interpretation_concern_count=len(reply.interpretation_concerns),
    )


proof_support = previous.proof_support
component_catalog = previous.component_catalog
citation_catalog = previous.citation_catalog
catalog_identity = previous.catalog_identity
