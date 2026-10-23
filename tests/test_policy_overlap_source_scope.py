"""The ordinary gate must distinguish message content from policy restrictions."""

import hashlib
import importlib.util
from pathlib import Path

import pytest

from app.translation.policy_overlap import classify_policy_overlap


MESSAGE = "The department will send you information about how to renew your licence."
TARGET = {"may_renew_licence": {"renew"}}


def classify(text=MESSAGE, source=None, targets=None):
    return classify_policy_overlap(
        [text], policy_text=text if source is None else source,
        target_actions=TARGET if targets is None else targets,
    )


@pytest.mark.parametrize(("text", "targets"), [
    (MESSAGE, TARGET),
    ("Our administrator will provide information about how to cancel a booking.",
     {"may_cancel_booking": {"cancel"}}),
    ("Your coordinator will write to you setting out details of how to contest the result.",
     {"may_contest_result": {"contest"}}),
    ("Afterwards the organisation will publish information about how to apply for funding.",
     {"may_apply_for_funding": {"apply"}}),
])
def test_distinct_source_bound_message_payload(text, targets):
    audit = classify(text, targets=targets)
    row = audit["fragments"][0]
    assert not row["blocking"]
    assert row["classification"] == "separate_communication_payload"
    assert row["source_offsets"] == {"start": 0, "end": len(text)}
    assert row["actor"] and row["primary_act"]
    assert audit["policy_sha256"] == hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.parametrize("source", [
    "", "A different policy.", MESSAGE + "\n" + MESSAGE,
    "Only if eligible: " + MESSAGE,
    MESSAGE + " unless approval has been given.",
    "Requirements:\n" + MESSAGE,
    "conditions for renewal\n" + MESSAGE,
    "You must do the following:\n" + MESSAGE,
    "Before renewal:\n" + MESSAGE,
    "To renew:\n" + MESSAGE,
    "Approval required\n" + "Background details.\n" * 100 + MESSAGE,
    MESSAGE + "\nYou must await the letter before renewing.",
])
def test_missing_ambiguous_clipped_or_governed_source_keeps_gate(source):
    assert classify(source=source)["blocking_fragments"] == [MESSAGE]


@pytest.mark.parametrize("text", [
    "The department will need to send you information about how to renew your licence.",
    "The department will send you required information about how to renew your licence.",
    "The department will send you information about how to renew your licence only if eligible.",
    "Before you renew your licence the department will send information about it.",
    "The department must approve before you renew your licence.",
    "Your licence will expire if you renew without approval.",
    "The department will send you information about how to renew your licence and reject it.",
    "The department will send you information about how to renew your licence. Await approval.",
    "The department will send information about how to renew:\nSubmit your papers.",
    "The department will send information about how to renew:",
    "Renewal follows receipt of the department's letter.",
    "The department should have a written licence renewal procedure.",
    "The department will send your renewal licence.",
    "The department will send information about how to renew your licence which closes tomorrow.",
    "The department will send information about how to renew your licence following clearance.",
])
def test_other_acts_uncertain_force_and_cross_actor_prerequisites_keep_gate(text):
    assert classify(text)["blocking_fragments"] == [text]


@pytest.mark.parametrize("targets", [
    {}, {"licence_response": set()}, {"may_send_information": {"send"}},
    {"may_receive_licence": {"receive"}}, {"may_get_licence": {"get"}},
    {"may_renew_licence": {"renew"}, "may_read_information": {"read"}},
    {"may_cancel_licence": {"cancel"}},
])
def test_unknown_same_event_and_compound_targets_keep_gate(targets):
    assert classify(targets=targets)["blocking_fragments"] == [MESSAGE]


def test_nonbinding_message_does_not_hide_second_restriction():
    restriction = "You cannot renew your licence without approval."
    source = MESSAGE + "\n\nBackground\n" + restriction
    audit = classify_policy_overlap([MESSAGE, restriction], policy_text=source, target_actions=TARGET)
    assert audit["nonblocking_fragments"] == [MESSAGE]
    assert audit["blocking_fragments"] == [restriction]


def test_complete_message_list_and_exact_offsets():
    message = ("Afterwards the organisation will write to you setting out its decision along with:\n"
               "details of its decision\ninformation about how to contest the result")
    source = "Outcome\n" + message + "\nContesting a result\nOther text."
    row = classify(message, source, {"may_contest_result": {"contest"}})["fragments"][0]
    assert not row["blocking"]
    assert source[row["source_offsets"]["start"]:row["source_offsets"]["end"]] == message


@pytest.mark.parametrize("modal", ["will", "should"])
def test_communication_after_queried_event(modal):
    text = f"After the renewal meeting your coordinator {modal} write to you setting out the result."
    audit = classify(text, targets={"may_renewal": {"renewal"}})
    assert audit["fragments"][0]["classification"] == "communication_after_queried_event"
    assert not audit["blocking_fragments"]


@pytest.mark.parametrize("text", [
    "After the renewal meeting your coordinator must write to you setting out the result.",
    "After the renewal meeting your coordinator should write to you before you renew the licence.",
    "Before the renewal meeting your coordinator should write to you setting out the result.",
    "After the renewal meeting your coordinator should approve the licence.",
    "After the renewal closes tomorrow your coordinator should write to you setting out the result.",
])
def test_other_post_event_acts_and_prerequisites_stay_unresolved(text):
    assert classify(text, targets={"may_renewal": {"renewal"}})["blocking_fragments"] == [text]


DOCUMENT = "Your coordinator should put the renewal procedure in writing and share it with staff."
CONTENTS = ("It should include information about:\nhow to renew the licence\n"
            "who to write to if the contact person is absent\n"
            "a session with the coordinator to discuss the issue\nhow often each stage should occur")


def test_source_bound_document_contents_including_conditional_contact_question():
    source = DOCUMENT + "\n" + CONTENTS
    audit = classify(CONTENTS, source)
    row = audit["fragments"][0]
    assert row["classification"] == "separate_document_contents"
    assert not row["blocking"]
    binding = row["referent_evidence"]
    assert source[binding["start"]:binding["end"]] == binding["quote"] == DOCUMENT


@pytest.mark.parametrize("source", [
    CONTENTS,
    "The coordinator will arrange a meeting.\n" + CONTENTS,
    "Your coordinator must put the renewal procedure in writing.\n" + CONTENTS,
    DOCUMENT + "\n" + CONTENTS + "\nhow to renew only if approval has been given",
    DOCUMENT + "\n" + CONTENTS + "\nyou must renew before the deadline",
    DOCUMENT + "\n" + CONTENTS.replace("who to write", "who to renew"),
    DOCUMENT + "\n" + CONTENTS.replace("how to renew the licence", "how to renew if eligible"),
])
def test_unbound_documents_direct_commands_and_target_conditions_keep_gate(source):
    text = source[source.index("It should"):]
    assert classify(text, source)["blocking_fragments"] == [text]


def test_empty_fragment_is_not_a_release_or_a_crash():
    assert classify(" ", " ")["blocking_fragments"] == [" "]


@pytest.mark.parametrize("reason", ["prediction", "descriptive", "procedural", "unparsed", "", "must block"])
def test_reason_cannot_remove_a_lexical_candidate_or_supply_a_certificate(reason):
    repo = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("arc_overlap_test", repo / "bench/arc_bench.py")
    arc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(arc)
    matches = arc.unsupported_fragments_overlapping_query(
        [{"text": MESSAGE, "reason": reason}], "May I renew my licence?",
        {"op": "ref", "symbol_id": "may_renew_licence"},
    )
    assert matches == [MESSAGE]
    assert classify(source="")["blocking_fragments"] == matches
    assert not classify()["blocking_fragments"]
