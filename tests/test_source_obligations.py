import copy
import itertools

import pytest
from app.translation import construct_service
from app.translation import obligation_service as service
from app.translation.decision import fingerprint
from app.translation.obligation_compiler import assemble, governing_clauses, validate_catalog

from bench.obligation_controls import envelope, fact_fixture, fixture

COMPLETE = {"registered": True, "age": 20, "local": True, "active": True, "suspended": False}


def test_source_frame_is_independent_of_question_scenario_and_candidate():
    public, _, _, _ = fixture()
    frame = service.source_request(public.policy_text)
    assert set(frame["payload"]) == {
        "policy_text",
        "source_sha256",
        "source_units",
        "source_outline",
    }
    assert service.source_request(public.policy_text) == frame
    assert (
        service.source_request(public.policy_text + "\n")["request_sha256"]
        != frame["request_sha256"]
    )
    assert not {"question", "scenario", "candidate", "answer"} & frame["payload"].keys()


def test_derived_inventory_preserves_the_existing_compiler_contract():
    public, catalog, proposal, scenario = fixture(COMPLETE)
    accepted, goal, policy = assemble(public, catalog, proposal)
    assert accepted == proposal
    assert construct_service.decide_routes(public, goal, policy, scenario)["answer"] == "yes"
    assert len(policy.units) == 5
    assert all(u.bindings for u in policy.units if u.disposition != "irrelevant")
    assert governing_clauses(catalog, "entry") == {
        "qualification",
        "qualified_definition",
        "local_scope",
        "suspension",
        "active_pass",
        "complete_routes",
    }


@pytest.mark.parametrize(
    "cid", ["active_pass", "suspension", "local_scope", "qualified_definition"]
)
def test_a_governing_clause_cannot_be_excluded_as_not_independently_decisive(cid):
    public, catalog, proposal, _ = fixture(COMPLETE)
    raw = proposal.model_dump(mode="json")
    use = next(u for u in raw["uses"] if u["clause_id"] == cid)
    use.update(
        relevance="excluded",
        bindings=[],
        exclusion_basis="decision_facet",
        rationale="This does not independently grant the exact requested permission.",
    )
    # Remove the construct too, so only the governance check can detect the omission.
    if cid == "active_pass":
        raw["policy"]["requirements"] = []
    elif cid == "suspension":
        raw["policy"]["routes"][0]["exceptions"] = []
    elif cid == "local_scope":
        raw["policy"]["routes"][0]["scope"] = []
    else:
        raw["policy"]["definitions"] = []
    with pytest.raises(ValueError, match="missing governing clause"):
        assemble(public, catalog, raw)


def test_an_applicable_but_unrepresentable_clause_binds_a_gap_without_metadata_failure():
    public, catalog, proposal, _ = fixture(COMPLETE)
    raw = proposal.model_dump(mode="json")
    raw["policy"]["requirements"] = []
    evidence = next(f["evidence"] for f in raw["policy"]["facts"] if f["symbol_id"] == "active")
    raw["policy"]["gaps"] = [
        {
            "gap_id": "active_meaning",
            "evidence": evidence[0],
            "reason": "This active-pass relationship has an explicitly unresolved interpretation.",
            "affects_query": True,
        }
    ]
    next(u for u in raw["uses"] if u["clause_id"] == "active_pass")["bindings"] = [
        {"owner_id": "gap:active_meaning"}
    ]
    result = service.run_item(public, catalog, lambda phase, frame: envelope(frame, raw))
    assert result["status"] == "completed" and result["stop_code"] == "unconditional_source_gap"
    assert [e["phase"] for e in result["source_obligations"]["events"]] == ["assembly"]


def test_source_force_and_decision_facets_cannot_be_upgraded_to_fit_a_query():
    public, catalog, proposal, _ = fixture(COMPLETE)
    raw = catalog.model_dump(mode="json")
    next(c for c in raw["clauses"] if c["clause_id"] == "entry")["kind"] = "discretion"
    proposal = proposal.model_copy(update={"catalog_sha256": fingerprint(raw)})
    with pytest.raises(ValueError, match="executable force"):
        assemble(public, raw, proposal)
    raw = catalog.model_dump(mode="json")
    next(c for c in raw["clauses"] if c["clause_id"] == "entry")["subject"]["level"] = "award"
    proposal = proposal.model_copy(update={"catalog_sha256": fingerprint(raw)})
    with pytest.raises(ValueError, match="decision-facet"):
        assemble(public, raw, proposal)


@pytest.mark.parametrize(
    "defect",
    ["unknown_unit", "missing_unit", "missing_governor", "background_governs", "wrong_source"],
)
def test_catalog_consistency_checks_cover_source_and_relationships(defect):
    public, catalog, _, _ = fixture()
    raw = catalog.model_dump(mode="json")
    if defect == "unknown_unit":
        raw["clauses"][0]["unit_ids"] = ["u9999"]
    elif defect == "missing_unit":
        raw["clauses"].pop()
    elif defect == "missing_governor":
        raw["clauses"][1]["governs"] = ["invented"]
    elif defect == "background_governs":
        raw["clauses"][1]["kind"] = "context"
    else:
        raw["source_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        validate_catalog(public.policy_text, raw)


def test_source_repair_is_finite_and_does_not_admit_an_identical_invalid_catalog():
    public, catalog, _, _ = fixture()
    raw = catalog.model_dump(mode="json")
    raw["clauses"].pop()
    calls = []

    def take(phase, frame):
        calls.append(phase)
        return envelope(frame, raw)

    result = service.run_document(public.policy_text, take)
    assert result["status"] == "error" and "no progress" in result["reason"]
    assert calls == ["source_obligations", "source_repair"]


def test_assembly_omission_gets_one_specific_repair_before_grounding():
    public, catalog, proposal, scenario = fixture(COMPLETE)
    raw = proposal.model_dump(mode="json")
    raw["policy"]["requirements"] = []
    next(u for u in raw["uses"] if u["clause_id"] == "active_pass").update(
        relevance="excluded", bindings=[], exclusion_basis="decision_facet"
    )
    calls = []

    def take(phase, frame):
        calls.append(phase)
        if phase == "assembly":
            return envelope(frame, raw)
        if phase == "assembly_repair":
            assert (
                "missing governing clause active_pass"
                in frame["payload"]["structural_diagnostics"]["reason"]
            )
            return envelope(frame, proposal)
        return envelope(frame, scenario)

    result = service.run_item(public, catalog, take)
    assert result["answer"] == "yes"
    assert calls == ["assembly", "assembly_repair", "scenario"]


@pytest.mark.parametrize("action", ["enter", "receive_support", "operate"])
def test_partial_observations_match_an_independent_truth_table(action):
    for values in itertools.product([None, False, True], repeat=3):
        observed = {
            "registered": True,
            "age": 20,
            **{
                k: v
                for k, v in zip(["local", "active", "suspended"], values, strict=True)
                if v is not None
            },
        }
        public, catalog, proposal, scenario = fixture(observed, action)
        calls = []

        def take(phase, frame, calls=calls, proposal=proposal, scenario=scenario):
            calls.append(phase)
            return envelope(frame, proposal if phase == "assembly" else scenario)

        result = service.run_item(public, catalog, take)
        answers = {
            local and active and not suspended
            for local, active, suspended in itertools.product(
                *[(v,) if v is not None else (False, True) for v in values]
            )
        }
        expected = "yes" if answers == {True} else "no" if answers == {False} else "conditional"
        assert result["answer"] == expected
        assert calls == ["assembly", "scenario"]


def test_scenario_seed_reuse_requires_complete_frame_identity():
    public, catalog, proposal, scenario = fixture(COMPLETE)
    _, goal, policy = assemble(public, catalog, proposal)
    frame = construct_service.request_for("scenario", public, goal, policy)
    seed = {"request": frame, "receipt": envelope(frame, scenario)}
    result = service.run_item(
        public, catalog, lambda phase, request: envelope(request, proposal), scenario_seed=seed
    )
    assert result["answer"] == "yes"
    assert result["source_obligations"]["events"][-1]["origin"] == "identical_parent_request"
    changed = copy.deepcopy(seed)
    changed["request"]["prompt"] += "\nchanged"
    phases = []

    def take(phase, request):
        phases.append(phase)
        return envelope(request, proposal) if phase == "assembly" else None

    result = service.run_item(public, catalog, take, scenario_seed=changed)
    assert result["status"] == "pending" and phases == ["assembly", "scenario"]


def test_empty_observation_vocabulary_needs_no_grounder_or_model_reply():
    public, catalog, proposal = fact_fixture()
    calls = []

    def take(phase, frame):
        calls.append(phase)
        return envelope(frame, proposal)

    result = service.run_item(public, catalog, take)
    assert result["answer"] == "yes" and calls == ["assembly"]
    automatic = result["source_obligations"]["automatic_grounding"]
    assert automatic["request"]["payload"]["facts"] == []
    assert automatic["receipt"]["provider"] == "deterministic-local"
    assert automatic["receipt"]["response"] == {"observations": [], "issues": [], "diagnostics": []}


@pytest.mark.parametrize(
    "frame",
    [
        {"phase": "assembly", "payload": {"scenario": "", "facts": []}},
        {"phase": "scenario", "payload": {"scenario": "", "facts": [{"symbol_id": "x"}]}},
    ],
)
def test_empty_grounding_refuses_other_phases_or_nonempty_vocabularies(frame):
    with pytest.raises(ValueError, match="empty primitive"):
        service.empty_grounding(frame)


def test_live_source_cache_is_shared_across_distinct_questions_by_complete_identity():
    from app.llm.provider import FixtureStructuredOutputProvider

    public, catalog, proposal = fact_fixture()
    second, same_catalog, second_proposal = fact_fixture("Does an assistance hotline exist?")
    assert catalog == same_catalog
    provider = FixtureStructuredOutputProvider([catalog, proposal, second_proposal])
    cache = {}
    a = service.run_live(public, provider, source_cache=cache)
    b = service.run_live(second, provider, source_cache=cache)
    assert a["answer"] == b["answer"] == "yes" and len(cache) == 1
    assert [r["phase"] for r in a["receipts"]] == ["source_obligations", "assembly"]
    assert [r["phase"] for r in b["receipts"]] == ["assembly"]
    next(iter(cache.values()))["request"]["prompt"] += "\nchanged"
    with pytest.raises(ValueError, match="cache request changed"):
        service.run_live(second, provider, source_cache=cache)
    cached = next(iter(cache.values()))
    cached["request"] = service.source_request(public.policy_text)
    cached["result"]["catalog"]["clauses"][0]["statement"] = (
        "A changed meaning is not the admitted cached extraction."
    )
    with pytest.raises(ValueError, match="cache catalog changed"):
        service.run_live(second, provider, source_cache=cache)


def test_missing_an_affirmative_route_is_not_a_negative_answer():
    public, catalog, proposal, scenario = fixture({**COMPLETE, "local": False})
    public = public.model_copy(
        update={
            "policy_text": public.policy_text.rsplit("\n", 1)[0]
            + "\nOther source routes may exist."
        }
    )
    raw_catalog = catalog.model_dump(mode="json")
    raw_catalog["source_sha256"] = fingerprint(public.policy_text)
    closure = next(c for c in raw_catalog["clauses"] if c["clause_id"] == "complete_routes")
    closure.update(
        kind="context",
        statement="The source does not claim the known route is exhaustive.",
        governs=[],
    )
    raw = proposal.model_dump(mode="json")
    raw["catalog_sha256"] = fingerprint(raw_catalog)
    raw["policy"]["exhaustive"] = []
    use = next(u for u in raw["uses"] if u["clause_id"] == "complete_routes")
    use.update(relevance="excluded", bindings=[], exclusion_basis="background")
    result = service.run_item(
        public,
        raw_catalog,
        lambda phase, frame: envelope(frame, raw if phase == "assembly" else scenario),
    )
    assert result["status"] == "completed" and result["answer"] == "abstain"


def test_a_qualifier_cannot_be_attached_to_an_unrelated_target_as_a_coverage_checkbox():
    public, catalog, proposal, _ = fixture(COMPLETE)
    raw = proposal.model_dump(mode="json")
    requirement = raw["policy"]["requirements"][0]
    requirement["target"] = {
        **requirement["target"],
        "symbol_id": "other",
        "action": "leave",
        "object": "another service",
    }
    raw["policy"]["targets"].append(requirement["target"])
    raw["policy"]["symbols"].append(
        {
            "symbol_id": "other",
            "kind": "permission",
            "description": "A distinct target.",
            "actor": "participant",
            "object": "another service",
        }
    )
    with pytest.raises(ValueError, match="missing governing clause active_pass"):
        assemble(public, catalog, raw)


def test_repair_requests_are_identical_across_python_hash_seeds():
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    program = """from bench.obligation_controls import fixture,envelope
from app.translation.obligation_service import run_item
p,c,a,s=fixture();r=a.model_dump(mode="json")
r["policy"]["routes"][0]["scope"]=[]
r["policy"]["routes"][0]["exceptions"]=[]
for u in r["uses"]:
 if u["clause_id"] in {"suspension","local_scope"}:u.update(relevance="excluded",bindings=[],exclusion_basis="decision_facet")
frames=[]
def take(n,q):
 frames.append(q)
 return envelope(q,r) if n=="assembly" else None
run_item(p,c,take)
print(frames[-1]["request_sha256"])
"""
    hashes = []
    for seed in ["1", "2"]:
        env = dict(
            os.environ,
            PYTHONHASHSEED=seed,
            PYTHONPATH=os.pathsep.join([str(root), str(root / "backend")]),
        )
        result = subprocess.run(
            [sys.executable, "-c", program],
            cwd=root,
            env=env,
            text=True,
            capture_output=True,
            check=True,
        )
        hashes.append(result.stdout.strip())
    assert hashes[0] == hashes[1]


def test_invalid_observation_is_owned_by_scenario_and_does_not_reopen_assembly():
    public, catalog, proposal, _ = fixture(COMPLETE)
    raw = {
        "observations": [
            {
                "assertion": {"op": "ref", "symbol_id": "allowed"},
                "evidence": [{"start": 0, "end": len(public.scenario), "quote": public.scenario}],
                "interpretation": "Invalid attempt to observe a decision conclusion.",
            }
        ],
        "issues": [],
        "diagnostics": [],
    }
    calls = []

    def take(phase, frame):
        calls.append(phase)
        return envelope(frame, proposal if phase == "assembly" else raw)

    result = service.run_item(public, catalog, take)
    assert result["status"] == "error" and result["repair_plan"]["owner"] == "scenario"
    assert calls == ["assembly", "scenario"]
