"""Require exact source-backed components without changing the ordinary answer."""

import pytest

from bench.portfolio_corpus_checks import Capture
from bench.portfolio_direct_contract import prepare, request, unpack
from bench.portfolio_finding_structure import STAGE_TRANSITION, support_slots
from bench.portfolio_fresh_selection import collect_batch
from bench.portfolio_route_admission import admit_route_finding, review_request
from bench.roadmap_full_inputs import canonical, digest, policy_id

ON_TIME = "Keep the records for five years if the return was filed by its deadline."
LATE = "Keep the records for two years if the return was filed after its deadline."
DECISION = "The agency decides whether a reported site requires remediation."
ACTION = "If the agency determines that remediation is required, the council issues a remediation notice."
PACKETS = {
    "alternatives": (ON_TIME + "\n" + LATE, "How long must I keep the records?", "I filed the return on January 7.",
                     "Record retention period", "The return was filed by its deadline.", "rule"),
    "dependent_stage": (DECISION + "\n" + ACTION, "What will the council do after my report?", "I reported the site.",
                        "Council issues the remediation notice", "The agency determined that remediation is required.", "route"),
}


def fixture(kind):
    policy, question, scenario, title, condition, subject = PACKETS[kind]
    packet = {"question": question, "scenario": scenario, "url": "policy"}

    def citation(text):
        return {"source": policy_id(policy), "quote": text}

    if kind == "alternatives":
        structure = {"kind": kind, "if_true": {"outcome": "Keep records for five years.", "policy_evidence": citation(ON_TIME)},
                     "if_false": {"outcome": "Keep records for two years.", "policy_evidence": citation(LATE)}}
    else:
        structure = {"kind": kind, "prior_stage": "Agency determines whether remediation is required",
                     "prior_evidence": citation(DECISION)}
    finding = {"subject": subject, "route": title, "condition": condition, "status": "conditional",
               "policy_evidence": citation(policy if kind == "alternatives" else ACTION),
               "scenario_quote": None, "structure": structure}
    primary = {"answer": "abstain", "rationale": "The deciding fact is unreported.",
               "gap": "The deciding fact.", "evidence": citation(policy)}
    return packet, policy, primary, finding


def collect(packet, policy, primary, finding, *, structured=True):
    result = prepare({"c": packet}, {"policy": policy}, with_rule_applicability=True,
                     with_structured_findings=structured)
    batch, = result["batches"]
    frame, = batch["members"]
    wire = batch["wire"].encode()
    raw = f"CASE {frame} ".encode() + canonical(primary | {"route_finding": finding})
    assert unpack(wire)[frame].get("with_structured_findings", False) == structured
    return collect_batch("direct", batch["members"], wire, raw)["cases"]["c"]


def review_args(kind):
    packet, policy, primary, finding = fixture(kind)
    inputs = request(packet, policy)["inputs"]
    capture = collect(packet, policy, primary, finding)
    return (inputs, {"status": "valid", "surface": primary}, inputs, capture), finding


def vote(args, finding, *, indexed=False):
    question = args[0]["question"]
    policy = finding["policy_evidence"]
    if indexed:
        policy = {"first": "p0001", "last": "p0002"} if finding["subject"] == "rule" else {"first": "p0002"}
    return {"coherence": "coherent", "scope": "applicable", "coverage": "complete",
            "governing_rule": policy, "reason": "The consequence depends on the missing fact.",
            "prerequisites": [{"condition": finding["condition"], "policy_evidence": policy,
                               "state": "unreported", "required_truth": True, "scenario_quote": None,
                               "question_fact_id": None}],
            "question_scope": "conditional_guidance",
            "question_polarity": {"question": question, "target_action": None, "yes_commitment": "The outcome is settled.",
                                  "rationale_conclusion": "unresolved", "rationale_quote": None,
                                  "route_conclusion": "unresolved"}, "rule_effect": "unresolved",
            "component_support": dict.fromkeys(support_slots(finding["structure"]), "supported")}


def admit(args, *votes, indexed=False):
    pin = digest(canonical(review_request(*args, use_passage_ids=indexed)))
    captures = [Capture(f"isolated-{number}", pin, canonical(value), "gpt-6-luna")
                for number, value in enumerate(votes)]
    return admit_route_finding(*args, captures, use_passage_ids=indexed)


@pytest.mark.parametrize("kind", PACKETS)
@pytest.mark.parametrize("indexed", [False, True])
def test_structured_wire_and_two_reviews_preserve_the_primary(kind, indexed):
    args, finding = review_args(kind)
    assert args[3]["route_finding_status"] == "bound"
    offered = review_request(*args, use_passage_ids=indexed)
    assert "conditional_effect" not in offered["schema"]["required"]
    assert {"component_support", "question_scope", "question_polarity"} <= set(offered["schema"]["required"])
    row = vote(args, finding, indexed=indexed)
    selected = admit(args, row, row, indexed=indexed)
    assert selected["route_admission"]["status"] == "admitted"
    assert selected["surface"] == args[1]["surface"] | {"route_finding": finding}


@pytest.mark.parametrize("kind", PACKETS)
def test_legacy_wire_cannot_accept_a_structured_sidecar(kind):
    packet, policy, primary, finding = fixture(kind)
    conflict = collect(packet, policy, primary, finding, structured=False)
    assert conflict["route_finding_status"] == "invalid"
    assert conflict["surface"] == primary | {"route_finding": None}


def test_aliased_alternatives_and_unbound_stage_evidence_are_rejected():
    packet, policy, primary, finding = fixture("alternatives")
    finding["structure"]["if_false"] = finding["structure"]["if_true"]
    assert collect(packet, policy, primary, finding)["route_finding_status"] == "invalid"
    packet, policy, primary, finding = fixture("dependent_stage")
    finding["structure"]["prior_stage"] = finding["route"].upper()
    assert collect(packet, policy, primary, finding)["route_finding_status"] == "invalid"
    finding["structure"]["prior_stage"] = "Earlier decision"
    finding["structure"]["prior_evidence"]["quote"] = "Invented policy sentence."
    assert collect(packet, policy, primary, finding)["route_finding_status"] == "invalid"


def test_unsupported_branch_and_substituted_deciding_fact_prevent_admission():
    args, finding = review_args("alternatives")
    row = vote(args, finding)
    invalid = row | {"component_support": {"if_true": "supported", "if_false": "unsupported"},
                     "prerequisites": [row["prerequisites"][0] | {"condition": "The records are digital."}]}
    result = admit(args, row, invalid)
    assert result["route_admission"]["status"] == "withheld"
    assert result["surface"] == args[1]["surface"]
    assert result["route_admission"]["reviews"][1]["blockers"] == [
        "unsupported_finding_component", "unbound_deciding_condition",
    ]


def test_an_available_earlier_stage_does_not_establish_its_decision():
    args, finding = review_args("dependent_stage")
    row = vote(args, finding)
    premature = row | {"prerequisites": [row["prerequisites"][0] | {
        "condition": "The site was reported.", "state": "established", "scenario_quote": "I reported the site.",
    }]}
    result = admit(args, row, premature)
    assert result["surface"] == args[1]["surface"]
    assert result["route_admission"]["reviews"][1]["blockers"] == [
        "route_status_unsupported", "unbound_deciding_condition",
    ]


def transition_fixture():
    packet, policy, primary, finding = fixture("dependent_stage")
    structure = finding["structure"] | {"prior_stage": DECISION.removesuffix("."),
                                       "trigger_quote": "If the agency determines that remediation is required"}
    finding = finding | {"route": "the council issues a remediation notice",
                         "condition": "the agency determines that remediation is required", "structure": structure}
    return packet, policy, primary, finding


def test_directional_packet_binds_the_exact_clause_and_requires_independent_dependency_support():
    packet, policy, primary, finding = transition_fixture()
    capture = collect(packet, policy, primary, finding, structured=STAGE_TRANSITION)
    assert capture["route_finding_status"] == "bound"
    inputs = request(packet, policy)["inputs"]
    args = (inputs, {"status": "valid", "surface": primary}, inputs, capture)
    offered = review_request(*args)
    assert offered["schema"]["properties"]["component_support"]["required"] == [
        "prior_stage", "dependent_stage", "stage_dependency",
    ]
    row = vote(args, finding)
    assert admit(args, row, row)["surface"] == primary | {"route_finding": finding}
    disagrees = row | {"component_support": row["component_support"] | {"stage_dependency": "unsupported"}}
    result = admit(args, row, disagrees)
    assert result["surface"] == primary
    assert result["route_admission"]["reviews"][1]["blockers"] == ["unsupported_finding_component"]


def test_reversing_the_quoted_stages_fails_before_review():
    packet, policy, primary, finding = transition_fixture()
    structure = finding["structure"]
    reversed_stage = finding | {"route": structure["prior_stage"], "policy_evidence": structure["prior_evidence"],
                                "structure": structure | {"prior_stage": finding["route"],
                                                           "prior_evidence": finding["policy_evidence"]}}
    capture = collect(packet, policy, primary, reversed_stage, structured=STAGE_TRANSITION)
    assert capture["route_finding_status"] == "invalid"
    assert capture["surface"] == primary | {"route_finding": None}
    inputs = request(packet, policy)["inputs"]
    assert review_request(inputs, {"status": "valid", "surface": primary}, inputs, capture) is None


def test_directional_wire_has_no_ordinary_conditional_route_fallback():
    packet, policy, primary, generic = fixture("dependent_stage")
    flat = {key: value for key, value in generic.items() if key != "structure"}
    for finding in (generic, flat):
        assert collect(packet, policy, primary, finding, structured=STAGE_TRANSITION)["route_finding_status"] == "invalid"
    assert collect(packet, policy, primary, generic)["route_finding_status"] == "bound"
    _, _, _, directional = transition_fixture()
    assert collect(packet, policy, primary, directional)["route_finding_status"] == "invalid"


def test_action_must_follow_the_offered_trigger_before_a_new_condition():
    packet, _, _, finding = transition_fixture()
    later = "If the owner refuses, the agency issues a fine."
    policy = "\n".join((DECISION, ACTION, later))
    citation = {"source": policy_id(policy), "quote": ACTION + "\n" + later}
    primary = {"answer": "abstain", "rationale": "The deciding fact is unreported.", "evidence": citation, "gap": None}
    finding = finding | {"route": "the agency issues a fine", "policy_evidence": citation,
                         "structure": finding["structure"] | {"prior_evidence": citation | {"quote": DECISION}}}
    assert collect(packet, policy, primary, finding, structured=STAGE_TRANSITION)["route_finding_status"] == "invalid"
