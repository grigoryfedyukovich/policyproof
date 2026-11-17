"""Primitive-witness source-gap review; prior contracts/replies remain unchanged.

Materiality is checked relative to an explicitly registered source-bound graph.
Without one, a reviewer can preserve unresolved/missing-rule findings, but cannot
manufacture a materiality proof from unrestricted additional-facts prose.
"""

from __future__ import annotations

import copy
import json
from typing import Annotated, Any, Literal

from pydantic import Field

from bench import answer_specific_experiment_io as io
from bench import answer_specific_materiality_witness_v1 as primitive
from bench import answer_specific_review as legacy
from bench import answer_specific_schema_presentation as presentation
from bench import answer_specific_source_gap_review_v2 as previous

PROTOCOL = "answer-specific-target-bound-source-gap-review-v3"
Binding = tuple[dict[str, Any], str]
normalize_findings = previous.normalize_findings
GUIDANCE = """
V3 replaces free-text additional_facts counterexamples with checked primitive
assignments. A material_case_fact must name a minimal set of varied primitive
fact IDs and two complete Boolean assignments producing
opposite answers under the SAME frozen graph. Every other assignment stays fixed.
Do not assign the target, a derived rule, an acceptance/removal outcome, or a new
source permission as a case fact. Established reported facts cannot vary. Unknown
facts remain unknown; completion values are hypothetical, never observations.
The registered graph is input, not something you may edit, replace or endorse.
Model identity is bound by code to this frozen request. Do not return hashes.
Return one JSON object without duplicate keys or non-finite values.
If primitive_materiality.available is false, no executable materiality proof is
available: keep the finding unresolved or use another justified gap classification.
Do not infer immateriality or a binary answer from an unavailable or failed proof.
All existing scope, source-gap, overlap and retain-or-abstain requirements apply.
"""


class MaterialFact(previous.Gap):
    kind: Literal["material_case_fact"]
    witness: primitive.Witness


Assessment = Annotated[
    MaterialFact
    | previous.MissingRule
    | previous.Nonmaterial
    | previous.IndependentBranch
    | previous.Unresolved,
    Field(discriminator="kind"),
]


class Review(legacy.Record):
    scope: previous.Scope
    literal_truth: previous.Truth
    gaps: dict[str, Assessment]
    gap_relationships: dict[str, previous.GapRelationship]
    decision: Literal["retain", "reject"]


def prepare_review_request(
    bundle: dict[str, Any],
    proposal: dict[str, Any],
    findings: list[dict[str, Any]],
    *,
    materiality_binding: Binding | None = None,
) -> dict[str, Any]:
    base = previous.prepare_review_request(bundle, proposal, findings)
    schema = copy.deepcopy(base["response_schema"])
    definitions = Review.model_json_schema()["$defs"]
    for name in ["MaterialFact", "Witness", "Completion"]:
        schema["$defs"][name] = copy.deepcopy(definitions[name])
    # Reuse the code-owned inventories and citation domains of the V2 request.
    for field, sources in [
        ("policy_evidence_ids", {"policy_text"}),
        ("context_evidence_ids", {"question", "scenario"}),
    ]:
        schema["$defs"]["MaterialFact"]["properties"][field]["items"] = {
            "enum": [r["citation_id"] for r in base["citation_catalog"] if r["source"] in sources]
        }
        schema["$defs"]["MaterialFact"]["properties"][field]["uniqueItems"] = True
    if materiality_binding is None:
        schema["$defs"]["MaterialFact"] = False
        model, digest = None, None
    else:
        model, digest = materiality_binding
        graph = primitive.verify_model(bundle, model, digest)
        facts = list(graph.primitive_fact_ids)
        schema["$defs"]["Completion"]["properties"]["assignments"] = {
            "type": "object",
            "properties": {f: {"type": "boolean"} for f in facts},
            "required": facts,
            "additionalProperties": False,
        }
        props = schema["$defs"]["Witness"]["properties"]
        props["varied_fact_ids"].update(items={"enum": facts}, uniqueItems=True)
        props["completions"]["allOf"] = [
            {"contains": {"properties": {"answer": {"const": a}}, "required": ["answer"]}}
            for a in ["yes", "no"]
        ]
    return legacy._seal(
        {
            **{k: copy.deepcopy(v) for k, v in base.items() if k != "request_sha256"},
            "protocol": PROTOCOL,
            "prompt": base["prompt"] + GUIDANCE,
            "primitive_materiality": {
                "available": model is not None,
                "registered_model": copy.deepcopy(model),
                "model_sha256": digest,
            },
            "response_schema": presentation.present_schema(schema),
        }
    )


def verify_review_request(
    bundle: dict[str, Any],
    proposal: dict[str, Any],
    request: dict[str, Any],
    *,
    materiality_binding: Binding | None = None,
) -> None:
    gaps = request.get("proposed_gaps")
    if not isinstance(gaps, dict) or list(gaps) != [f"g{n:03d}" for n in range(len(gaps))]:
        raise ValueError("primitive review gap inventory changed")
    findings = list(gaps.values())
    if request != prepare_review_request(
        bundle, proposal, findings, materiality_binding=materiality_binding
    ):
        raise ValueError("primitive materiality request or trusted registration changed")


def _strict_reply(raw: bytes) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate primitive-review JSON key")
            value[key] = item
        return value

    def nonfinite(value: str) -> None:
        raise ValueError("non-finite primitive-review JSON value")

    value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=nonfinite)
    if not isinstance(value, dict):
        raise ValueError("primitive review root must be one JSON object")
    return value


def validate_review(
    bundle: dict[str, Any],
    proposal: dict[str, Any],
    request: dict[str, Any],
    raw: bytes,
    *,
    native_review: tuple[dict[str, Any], dict[str, Any]] | None = None,
    materiality_binding: Binding | None = None,
) -> dict[str, Any]:
    verify_review_request(bundle, proposal, request, materiality_binding=materiality_binding)
    base = {
        "protocol": PROTOCOL,
        "request_sha256": request["request_sha256"],
        "raw_hex": raw.hex(),
        "raw_sha256": legacy._bytes_digest(raw),
        "release_authority": False,
        "semantic_truth_verified": False,
    }
    try:
        reply = Review.model_validate(_strict_reply(raw))
        witnesses = {}
        for identity, gap in reply.gaps.items():
            if isinstance(gap, MaterialFact):
                previous._cites(request, gap)
                if materiality_binding is None or native_review is None:
                    raise ValueError("materiality proof requires a trusted graph and native review")
                model, digest = materiality_binding
                witnesses[identity] = primitive.check_witness(
                    bundle,
                    proposal,
                    model,
                    digest,
                    gap.witness.model_dump(mode="json"),
                    native_review=native_review,
                )
        # Explicit internal projection reuses V2's unchanged common validators.
        # A material finding remains blocking as unresolved in that projection;
        # it can never create a new retain. Original raw bytes/hashes stay above.
        projection = reply.model_dump(mode="json")
        for identity in witnesses:
            gap = reply.gaps[identity]
            projection["gaps"][identity] = {
                **gap.model_dump(mode="json", exclude={"kind", "witness"}),
                "kind": "unresolved",
            }
        common_request = previous.prepare_review_request(
            bundle, proposal, list(request["proposed_gaps"].values())
        )
        common = previous.validate_review(
            bundle,
            proposal,
            common_request,
            io._canonical(projection),
            native_review=native_review,
        )
        if common["status"] != "valid":
            raise ValueError(common["error"])
    except (KeyError, TypeError, ValueError) as error:
        return {**base, "status": "invalid", "error": str(error)}
    return {
        **base,
        "status": "valid",
        "review": reply.model_dump(mode="json"),
        "decision": common["decision"],
        "blockers": [
            b.replace(".unresolved", ".material_case_fact")
            if b.removesuffix(".unresolved") in witnesses
            else b
            for b in common["blockers"]
        ],
        "materiality_witnesses": witnesses,
        "common_contract_projection": "material witnesses remain blocking; no raw reply rewrite",
    }


def verify_review_result(
    bundle: dict[str, Any],
    proposal: dict[str, Any],
    request: dict[str, Any],
    result: dict[str, Any],
    *,
    native_review: tuple[dict[str, Any], dict[str, Any]] | None = None,
    materiality_binding: Binding | None = None,
) -> None:
    if not isinstance(result, dict) or not isinstance(result.get("raw_hex"), str):
        raise ValueError("primitive review result has no literal response")
    rebuilt = validate_review(
        bundle,
        proposal,
        request,
        bytes.fromhex(result["raw_hex"]),
        native_review=native_review,
        materiality_binding=materiality_binding,
    )
    if rebuilt != result:
        raise ValueError("primitive review result changed")
