"""Scoped retrospective review with short, request-bound citation handles.

The two judgments and their citations are reviewer hypotheses. This module checks
bindings and response consistency; it verifies neither English meaning nor release
authority. Historical v1/v2 requests retain their original contracts.
"""

from __future__ import annotations

import copy
from typing import Literal

from pydantic import Field, StrictBool

from bench import source_fidelity_review_v2 as previous

evaluation, repair, base = previous.evaluation, previous.repair, previous.base
Record, digest = previous.Record, previous.digest
PROTOCOL = "source-fidelity-retrospective-review-v3"
Scope = Literal["scenario_derivation", "included_commitment_fidelity"]
JUDGMENT_SCOPES = {
    "scenario_derivation": (
        "Source support for the present target answer and its actual derivation, "
        "under the supplied scenario and explicit unknowns."
    ),
    "included_commitment_fidelity": (
        "Source fidelity of all included commitments: policy rules over their declared "
        "scope, and observations/query bindings within their declared case/context. "
        "Observed facts are not universal rules; irrelevant source clauses need not be encoded."
    ),
}
SOURCE_PROMPT = (
    previous.SOURCE_PROMPT
    + """
Citation handles such as c001 are local to this exact catalog. Return both the
source request hash and citation_catalog_sha256 exactly once in the response.
The short handle does not establish source identity without those bindings."""
)
COMPARE_PROMPT = (
    previous.COMPARE_PROMPT
    + """
Return two distinct cited judgments. scenario_derivation assesses the present
answer and actual proof under the supplied facts and unknowns. included_commitment_fidelity
assesses all included commitments over their declared scope, including rules not
needed by the present proof. Policy rules are checked over their declared scope;
observations and query bindings are checked within their declared case/context,
without treating observed facts as universal laws. A correct current answer can coexist with an overbroad
included rule. Apply that criterion consistently to missing guards and overlapping
trigger/exemption rules. An unused faulty rule must be repaired or explicitly
removed; a separate correct proof does not make its universal claim source-faithful.
Do not demand representation of unrelated source clauses that the candidate does
not claim to encode. An unqualified stated numerical range is not automatically an
estimate; do not invent unmentioned deviations. Generic current eligibility must
not silently become first-time-claim eligibility. If the source or frozen target
leaves new-claim versus continuing-payment scope unresolved, report that uncertainty
rather than assuming an exception absent.
Each finding and concern declares its affected scopes. A demonstrated source
defect in the present derivation also affects an included commitment, so such a
finding must name both scopes. Concerns may affect either scope independently.
Each judgment links exactly
the findings and concerns in that scope: defective for a demonstrated mismatch,
unresolved for uncertainty without a demonstrated mismatch, supported when neither
is reported. Answer impact remains separate: a defective derivation may have the
same answer as another valid derivation. Cite the basis of every judgment. These
are fallible reviewer assessments, not semantic certification. Recommend suspension
if either judgment is defective or unresolved. Copy citation_catalog_sha256 once;
select short local citation handles without copying their internal span hashes."""
)


class Inventory(previous.Inventory):
    citation_catalog_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Finding(previous.Finding):
    scopes: tuple[Scope, ...] = Field(min_length=1)


class InterpretationConcern(previous.InterpretationConcern):
    scopes: tuple[Scope, ...] = Field(min_length=1)


class Judgment(Record):
    status: Literal["supported", "defective", "unresolved"]
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    finding_ids: tuple[str, ...] = ()
    concern_ids: tuple[str, ...] = ()


class Recommendation(Record):
    comparison_request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    citation_catalog_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    recommend_suspend: StrictBool
    scenario_derivation: Judgment
    included_commitment_fidelity: Judgment
    source_translation_findings: tuple[Finding, ...] = ()
    interpretation_concerns: tuple[InterpretationConcern, ...] = ()


def citation_catalog(public):
    """Expose short local handles while retaining full exact-span identities."""
    return [
        dict(entry, citation_id=f"c{index:03d}", span_sha256=entry["citation_id"][5:])
        for index, entry in enumerate(previous.citation_catalog(public), 1)
    ]


def catalog_identity(public, catalog):
    return digest(dict(public_sha256=digest(public), entries=catalog))


def source_request(public, sealed_target):
    request = previous.source_request(public, sealed_target)
    request.pop("request_sha256")
    catalog = citation_catalog(request["public"])
    request.update(
        protocol=PROTOCOL,
        prompt=SOURCE_PROMPT,
        citation_catalog=catalog,
        citation_catalog_sha256=catalog_identity(request["public"], catalog),
        schema=Inventory.model_json_schema(),
    )
    return previous._seal(request)


def _verify_source(source):
    if source != source_request(source["public"], source["sealed_target"]):
        raise ValueError("source request binding or catalog changed")


def _catalog_binding(request, reply):
    if reply.citation_catalog_sha256 != request["citation_catalog_sha256"]:
        raise ValueError("reply belongs to a different citation catalog")


def validate_inventory(source, raw):
    _verify_source(source)
    inventory = Inventory.model_validate(raw)
    if inventory.source_request_sha256 != source["request_sha256"]:
        raise ValueError("inventory belongs to a different source request")
    _catalog_binding(source, inventory)
    previous._unique([clause.clause_id for clause in inventory.clauses], "clause identity")
    previous._evidence(source["citation_catalog"], inventory.clauses)
    return inventory.model_dump(mode="json")


def comparison_bundle(source, inventory_raw=None, **kwargs):
    """Reuse v2's provenance/solver checks without changing its global state."""
    _verify_source(source)
    inventory = None if inventory_raw is None else validate_inventory(source, inventory_raw)
    legacy_source = previous.source_request(source["public"], source["sealed_target"])
    bundle = previous.comparison_bundle(legacy_source, None, **kwargs)
    request = bundle["request"]
    request.pop("request_sha256")
    request.update(
        protocol=PROTOCOL,
        prompt=COMPARE_PROMPT,
        citation_catalog=source["citation_catalog"],
        citation_catalog_sha256=source["citation_catalog_sha256"],
        source_inventory=inventory,
        judgment_scopes=JUDGMENT_SCOPES,
        schema=Recommendation.model_json_schema(),
    )
    return dict(request=previous._seal(request), operator_status=bundle["operator_status"])


def _verify_comparison(request):
    body = {key: value for key, value in request.items() if key != "request_sha256"}
    if digest(body) != request["request_sha256"] or request["protocol"] != PROTOCOL:
        raise ValueError("comparison request binding changed")
    source = source_request(request["public"], request["sealed_target"])
    if (
        request["citation_catalog"] != source["citation_catalog"]
        or request["citation_catalog_sha256"] != source["citation_catalog_sha256"]
        or request["judgment_scopes"] != JUDGMENT_SCOPES
        or request["prompt"] != COMPARE_PROMPT
        or request["schema"] != Recommendation.model_json_schema()
    ):
        raise ValueError("comparison catalog, scopes, prompt or schema changed")
    if request["source_inventory"] is not None:
        validate_inventory(source, request["source_inventory"])
    # Reconstruct only the historical contract's view, then run its checks. Its
    # strict field set also rejects unexpected fields in the successor request.
    legacy = copy.deepcopy(body)
    for key in ("citation_catalog_sha256", "judgment_scopes"):
        legacy.pop(key)
    legacy.update(
        protocol=previous.PROTOCOL,
        prompt=previous.COMPARE_PROMPT,
        citation_catalog=previous.citation_catalog(request["public"]),
        source_inventory=None,
        schema=previous.Recommendation.model_json_schema(),
    )
    previous._verify_comparison(previous._seal(legacy))


def _judgment_consistency(reply):
    findings, concerns = reply.source_translation_findings, reply.interpretation_concerns
    previous._unique([finding.finding_id for finding in findings], "finding identity")
    previous._unique([concern.concern_id for concern in concerns], "concern identity")
    for record in (*findings, *concerns):
        previous._unique(record.scopes, "finding/concern scope")
    if any(
        "scenario_derivation" in finding.scopes
        and "included_commitment_fidelity" not in finding.scopes
        for finding in findings
    ):
        raise ValueError("a scenario source defect also affects an included commitment")
    for scope in JUDGMENT_SCOPES:
        judgment = getattr(reply, scope)
        previous._unique(judgment.finding_ids, "judgment finding identity")
        previous._unique(judgment.concern_ids, "judgment concern identity")
        expected_findings = {f.finding_id for f in findings if scope in f.scopes}
        expected_concerns = {c.concern_id for c in concerns if scope in c.scopes}
        if (
            set(judgment.finding_ids) != expected_findings
            or set(judgment.concern_ids) != expected_concerns
        ):
            raise ValueError("judgment links differ from scoped findings or concerns")
        expected = (
            "defective" if expected_findings else "unresolved" if expected_concerns else "supported"
        )
        if judgment.status != expected:
            raise ValueError("judgment status conflicts with its scoped findings or concerns")
    if reply.recommend_suspend != any(
        getattr(reply, scope).status != "supported" for scope in JUDGMENT_SCOPES
    ):
        raise ValueError("recommendation conflicts with scoped judgments")


def assess_recommendation(request, raw):
    _verify_comparison(request)
    reply = Recommendation.model_validate(raw)
    if reply.comparison_request_sha256 != request["request_sha256"]:
        raise ValueError("recommendation belongs to a different comparison request")
    _catalog_binding(request, reply)
    records = (*reply.source_translation_findings, *reply.interpretation_concerns)
    if any(record.component_id not in request["component_catalog"] for record in records):
        raise ValueError("unknown candidate component identity")
    previous._evidence(request["citation_catalog"], records)
    previous._evidence(
        request["citation_catalog"], [getattr(reply, scope) for scope in JUDGMENT_SCOPES]
    )
    _judgment_consistency(reply)
    return dict(
        publication_authority="none",
        semantic_truth_verified=False,
        recommend_suspend=reply.recommend_suspend,
        scenario_derivation=reply.scenario_derivation.status,
        included_commitment_fidelity=reply.included_commitment_fidelity.status,
        source_mismatch_count=len(reply.source_translation_findings),
        interpretation_concern_count=len(reply.interpretation_concerns),
    )


proof_support = previous.proof_support
component_catalog = previous.component_catalog
