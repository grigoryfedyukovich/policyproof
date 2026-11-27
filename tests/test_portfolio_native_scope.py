import json
from copy import deepcopy

from bench import portfolio_native
from bench.roadmap_full_inputs import canonical, digest, policy_id, read, seal

CASE = {
    "url": "https://www.gov.uk/permit",
    "question": "May I apply for a permit?",
    "scenario": "I am 18.",
}
RULE = "People aged 18 or over may apply."


def test_native_stage_retains_scope_ground_and_reproduces_older_collection(tmp_path, monkeypatch):
    region_rule = "Scotland uses a separate procedure."
    policy = f"{RULE}\n\n{region_rule}"
    case = "q"
    seen = []

    def capture_saved_reply(root, jobs, *_args, **_kwargs):
        ((job, raw),) = jobs.items()
        seen.append(raw)
        request = json.loads(raw[len(portfolio_native.INTRO.encode()) :])
        ids = {row["quote"]: row["citation_id"] for row in request["citation_catalog"]}
        return {
            job: {
                "status": "completed",
                "reply": {
                    "answer": "yes",
                    "interpretation": {
                        "yes_means": "The guide describes an adult permit route.",
                        "mode": "available_route",
                        "scope": "The route under this guide.",
                        "evidence_ids": [ids[RULE]],
                    },
                    "grounds": [
                        {"kind": "source_rule", "claim": RULE, "evidence_ids": [ids[RULE]]},
                        {
                            "kind": "source_rule",
                            "claim": region_rule,
                            "evidence_ids": [ids[region_rule]],
                        },
                    ],
                    "decisive_ground_indices": [0],
                    "uncertainties": [
                        {
                            "kind": "missing_fact",
                            "description": "The applicant's region is unknown.",
                            "affected_ground_indices": [1],
                            "evidence_ids": [ids[region_rule]],
                        }
                    ],
                    "assumptions": [],
                    "rationale": "The guide describes a route for adults.",
                },
            }
        }

    monkeypatch.setattr(portfolio_native, "run_jobs", capture_saved_reply)
    args = ("B", {case: CASE}, {CASE["url"]: policy}, {case: "c-" + "a" * 24}, [], tmp_path, 1)
    new_root = tmp_path / "current"
    current = portfolio_native.stage_predictions(new_root, *args)
    result = current[case]["result"]
    assert result["answer"] == "yes"
    assert result["evidence"] == {"source": policy_id(policy), "quote": RULE}
    scope = result["scope_evidence"]
    regional_evidence = [{"source": policy_id(policy), "quote": region_rule}]
    assert scope["decisive_ground_indices"] == [0]
    assert scope["interpretation"]["scope"] == "The route under this guide."
    assert scope["other_grounds"] == [
        {"index": 1, "kind": "source_rule", "claim": region_rule, "evidence": regional_evidence}
    ]
    assert scope["uncertainties"] == [
        {
            "kind": "missing_fact",
            "description": "The applicant's region is unknown.",
            "affected_ground_indices": [1],
            "evidence": regional_evidence,
        }
    ]
    assert portfolio_native.stage_predictions(new_root, *args) == current

    legacy = deepcopy(current)
    del legacy[case]["result"]["scope_evidence"]
    legacy_plan = read(new_root / "plan.json")
    assert legacy_plan.pop("projection") == portfolio_native.SCOPE_PROJECTION
    old_root = tmp_path / "legacy"
    seal(old_root / "plan.json", legacy_plan)
    seal(
        old_root / "collection.json",
        {"plan_sha256": digest(canonical(legacy_plan)), "outcomes": legacy},
    )
    assert portfolio_native.stage_predictions(old_root, *args) == legacy
    assert seen[0] == seen[1] == seen[2]
