"""Synthetic source-review receipts with an explicit, independent unit inventory."""

from app.translation import construct_service as service
from app.translation.construct_review import PolicyReview
from app.translation.decision import fingerprint


def approved_review(policy):
    rows = [
        (["u0001"], "excluded", ["structural"], [], "structural", "Document title"),
        (
            ["u0002"],
            "applies",
            ["definition", "fact"],
            ["definition:qualified_definition", "fact:registered", "fact:age", "fact:qualified"],
            None,
            "Qualified means registered and age at least eighteen",
        ),
        (
            ["u0003"],
            "applies",
            ["grant", "condition", "scope", "exception", "fact"],
            ["route:qualified_route", "fact:local", "fact:suspended"],
            None,
            "Qualified local participants have the route unless suspended",
        ),
        (
            ["u0004"],
            "applies",
            ["necessary", "fact"],
            ["requirement:active_required", "fact:active"],
            None,
            "An active pass is a necessary constraint on participation",
        ),
        (
            ["u0005"],
            "applies",
            ["exhaustive"],
            ["coverage:only_route"],
            None,
            "The source explicitly closes the alternative participation routes",
        ),
    ]
    return PolicyReview.model_validate(
        {
            "candidate_sha256": fingerprint(policy),
            "outcome": "approved",
            "summary": "The synthetic source's grant, requirement, definition, scope, exception and closure are all accounted for.",
            "assessments": [
                {
                    "unit_ids": ids,
                    "target_ids": ["allowed"],
                    "relevance": relevance,
                    "roles": roles,
                    "owner_ids": owners,
                    "exclusion_basis": basis,
                    "source_description": description,
                    "target_description": "Participant permission for the requested service",
                    "rationale": "The cited source unit has the recorded specific relationship to the fixed permission target.",
                }
                for ids, relevance, roles, owners, basis, description in rows
            ],
        }
    )


def envelope(request, value):
    return {
        "request_sha256": request["request_sha256"],
        "provider": "fixture",
        "model": "source-review-control",
        "response": value.model_dump(mode="json") if hasattr(value, "model_dump") else value,
    }


def seeds(public, goal, policy, scenario):
    result = {}
    for phase, value in [("goal", goal), ("policy", policy), ("scenario", scenario)]:
        request = service.request_for(phase, public, goal, policy, answer_mode="conditional")
        result[phase] = {"request": request, "receipt": envelope(request, value)}
    return result
