from bench.portfolio_corpus_checks import Capture
from bench.portfolio_extension import ExtensionPacket, generation_request
from bench.portfolio_extension_live import collect_capture, run, visible
from bench.roadmap_full_inputs import canonical, digest


def test_adapter_failure_keeps_visible_baseline_conditions():
    packet = ExtensionPacket(question="Can I apply?", scenario="", policy="Permit holders can apply.",
                             supplemental_evidence=[])
    incumbent = {"answer": "abstain", "selected_response": {"rationale": "Permit status is unknown."},
                 "qualified_or_criteria": [{"answer_text": "If you hold a permit, you may apply."}]}
    result = run(packet, lambda _: incumbent, lambda _, __: None)
    assert result["extension"]["status"] == "capture_failed"
    assert result["selected"] == incumbent
    assert result["visible"]["guidance"] == incumbent["qualified_or_criteria"]


def test_unverified_receipt_cannot_become_a_commitment():
    packet = ExtensionPacket(question="Can I apply?", scenario="", policy="Permit holders can apply.",
                             supplemental_evidence=[])
    wire = canonical(generation_request(packet))
    wrong = Capture("session", digest(wire), b"{}", "other-model")
    assert collect_capture(packet, wire, wrong)["status"] == "capture_identity_mismatch"
    assert visible(None)["answer"] == "failure"


def test_visible_variant_uses_responses_substantive_contents_and_common_shape():
    grounded = {"answer": "no", "selected_response": {"rationale": "The route excludes this year.",
        "proposition": "The route applies now.", "decisive_grounds": [
            {"claim": "The duration is limited.", "evidence": [{"quote": "for two years"}]}]},
        "qualified_or_criteria": [{"answer_text": "Check the applicant's other routes."}]}
    actual = visible(grounded)
    assert actual["guidance"][1:] == [{"text": "The route applies now."},
                                      {"text": "The duration is limited.", "evidence": [{"quote": "for two years"}]}]
    assert actual.keys() == visible(None).keys()
