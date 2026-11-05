"""Initial-only authoring guidance controls for v3.7.

This stage changes requests, not semantic validation.  Tests use authored fixtures
and never call a model.
"""

import copy
import json

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v33 as prior
import test_commitment_repair_v34_controls as controls

from bench import commitment_repair_v36 as previous
from bench import commitment_repair_v37 as repair


def write(path, value):
    path.write_text(json.dumps(value))


def test_initial_prompt_is_separate_concise_and_semantically_specific():
    assert repair.REPAIR_PROMPT == previous.PROMPT
    prompt = repair.INITIAL_PROMPT
    for repair_only in ("authoring_view", "repair_agenda", "symbol_roles", "action edit"):
        assert repair_only not in prompt
    assert "observed events from policy conclusions" in prompt
    assert "quoted belief is not an entitlement fact" in prompt
    assert "observations may assert only those facts, never derived or decision outputs" in prompt
    assert '"Need not apply"' in prompt and '"may not apply"' in prompt
    assert "unrelated" in prompt and "mistranslated rule" in prompt
    assert "quote_options" in prompt
    assert "exactly and completely" in prompt
    assert "do not\nshorten the quote" in prompt


def test_initial_prepare_omits_repair_only_empty_payload_fields(tmp_path):
    public = tmp_path / "public.json"
    target = tmp_path / "target.json"
    write(public, booking.PUBLIC)
    write(target, prior.sealed())
    job = tmp_path / "initial"
    repair.prepare(public, None, target, job, development=True)
    request = json.loads((job / "request.json").read_bytes())
    assert request["kind"] == "initial"
    assert request["prompt"] == repair.INITIAL_PROMPT
    assert request["schema"] == repair.Initial.model_json_schema()
    for key in ("authoring_view", "repair_agenda", "diagnostics", "symbol_roles"):
        assert key not in request["payload"]
    assert request["payload"]["quote_options"] == repair.quote_options(booking.PUBLIC)


def test_quote_options_are_complete_source_quote_records_not_first_match_locators():
    public = dict(
        id="quote-context",
        policy_text="Alpha clause.\nRepeated clause.\nBeta clause.\nRepeated clause.\nGamma clause.",
        scenario="A complete observed event.",
        question="Does the policy answer this question?",
    )
    options = repair.quote_options(public)
    assert options
    assert all(set(option) == {"source", "quote"} for option in options)
    repeated = [option for option in options if "Repeated clause." in option["quote"]]
    # In a short source both occurrences can expand to the same full-source
    # context. A single deduplicated, uniquely located quote is sufficient.
    assert repeated
    assert all(public[option["source"]].count(option["quote"]) == 1 for option in options)
    repair.base.resolve_quotes(public, options)
    with pytest.raises(ValueError, match="ambiguous"):
        repair.base.resolve_quotes(public, [dict(source="policy_text", quote="Repeated clause.")])


def test_distant_repeated_quotes_offer_distinct_unique_contexts():
    public = dict(
        booking.PUBLIC,
        policy_text=(
            "First section:\nRepeated clause.\n"
            + "First context. " * 30
            + "\nSecond section:\nRepeated clause.\n"
            + "Second context. " * 30
        ),
    )
    repeated = [
        option
        for option in repair.quote_options(public)
        if option["source"] == "policy_text" and "Repeated clause." in option["quote"]
    ]
    assert len({option["quote"] for option in repeated}) == 2
    assert all(public["policy_text"].count(option["quote"]) == 1 for option in repeated)


def need_not_fixture(*, include_unrelated_restriction):
    public = dict(
        id="need-not-control",
        policy_text=(
            "A person with a waiver need not apply. A person under a suspension may not apply."
        ),
        scenario="I have a waiver and I am not under a suspension.",
        question="May I apply?",
    )
    declarations = [
        controls.declaration("waiver"),
        controls.declaration("suspended"),
        controls.declaration("application_required", "decision"),
        controls.declaration("may_apply", "decision"),
    ]
    rules = [
        controls.rule(
            "waiver_removes_requirement",
            controls.implies(
                controls.ref("waiver"), controls.neg(controls.ref("application_required"))
            ),
            public,
            text="A person with a waiver need not apply.",
        )
    ]
    if include_unrelated_restriction:
        rules.append(
            controls.rule(
                "suspension_prohibits",
                controls.implies(
                    controls.ref("suspended"), controls.neg(controls.ref("may_apply"))
                ),
                public,
                text="A person under a suspension may not apply.",
            )
        )
    observations = [
        controls.observation("waiver", public),
        dict(
            origin="external_fact",
            assertion=controls.neg(controls.ref("suspended")),
            evidence=[controls.quote("scenario", public["scenario"])],
            interpretation="The person reports not being under a suspension.",
        ),
    ]
    raw = controls.initial(
        public,
        declarations,
        rules,
        observations,
        [("answer", controls.ref("may_apply"))],
    )
    return public, raw


def test_need_not_is_not_prohibition_and_unrelated_restriction_does_not_supply_permission():
    # The correct encoding leaves permission open.  Adding/removing the unrelated
    # suspension prohibition must not turn the waiver into either permission or
    # prohibition.  This is a semantic regression fixture, not a language parser.
    results = []
    for include in (False, True):
        public, raw = need_not_fixture(include_unrelated_restriction=include)
        results.append(
            repair.assess_initial(
                public, raw, sealed_target=controls.target(public, mode="permission")
            )
        )
    assert [result["answer"] for result in results] == ["abstain", "abstain"], results
    assert all(not result.get("certificate") for result in results)
    assert all(result["applied"] and result["errors"] == [] for result in results), results
    assert all(result["after"]["finding"] == "OPEN" for result in results), results


def fine_event_fixture():
    public = dict(
        id="observed-fine-event",
        policy_text="Drivers who park on a closed road may be fined.",
        scenario="I received a fine yesterday.",
        question="Did I receive a fine?",
    )
    raw = controls.initial(
        public,
        [
            controls.declaration("fine_received"),
            controls.declaration("parked_on_closed_road"),
            controls.declaration("fine_permitted", "decision"),
        ],
        [
            controls.rule(
                "closed_road_fine",
                controls.implies(
                    controls.ref("parked_on_closed_road"), controls.ref("fine_permitted")
                ),
                public,
            )
        ],
        [controls.observation("fine_received", public)],
        [("answer", controls.ref("fine_received"))],
    )
    return public, raw


def test_observed_fine_is_a_primitive_event_without_establishing_liability():
    public, raw = fine_event_fixture()
    repair.Initial.model_validate(raw)
    target = controls.target(public)
    event = repair.assess_initial(public, raw, sealed_target=target)
    assert event["answer"] == "yes" and event["applied"] and event["errors"] == [], event
    repair.verify_certificate(public, event["candidate"], target, event["certificate"])

    liability_public = dict(public, question="May I be fined for parking on a closed road?")
    liability_raw = copy.deepcopy(raw)
    liability_raw["queries"][0]["affirmative_query"] = controls.ref("fine_permitted")
    liability_raw["interpretation"] = liability_public["question"]
    liability = repair.assess_initial(
        liability_public,
        liability_raw,
        sealed_target=controls.target(liability_public, mode="permission"),
    )
    assert liability["answer"] == "abstain" and liability["applied"], liability
    assert liability["errors"] == [] and liability["after"]["finding"] == "OPEN", liability
    assert not liability.get("certificate")


def test_declaring_an_observed_event_as_a_decision_remains_rejected():
    public, raw = fine_event_fixture()
    raw["declarations"][0]["role"] = "decision"
    raw["outputs"].append("fine_received")
    repair.Initial.model_validate(raw)
    result = repair.assess_initial(public, raw, sealed_target=controls.target(public))
    assert result["answer"] == "abstain" and not result["applied"], result
    assert "observations must name declared primitive facts, never outputs" in result["errors"]
    assert not result.get("certificate")


@pytest.mark.parametrize(
    "belief", ["I believe I qualify for the grant.", "I believe I do not qualify for the grant."]
)
def test_reported_belief_perturbation_does_not_supply_entitlement(belief):
    # These are correctly classified, authored examples. The validator does not
    # parse English to detect a belief falsely relabelled as an external fact.
    public = dict(
        id="reported-entitlement-belief",
        policy_text="An applicant qualifies for the grant if and only if their residency is verified.",
        scenario="I have applied for the grant. " + belief,
        question="Do I qualify for the grant?",
    )
    raw = controls.initial(
        public,
        [controls.declaration("residency_verified"), controls.declaration("qualifies", "decision")],
        [
            controls.rule(
                "verified_residency",
                dict(
                    op="eq",
                    left=controls.ref("residency_verified"),
                    right=controls.ref("qualifies"),
                ),
                public,
            )
        ],
        [],
        [("answer", controls.ref("qualifies"))],
        uncertainties=[controls.missing(["residency_verified"], public)],
    )
    raw["reported_claims"] = [
        dict(
            origin="reported_belief",
            evidence=[controls.quote("scenario", belief)],
            interpretation="The applicant reports a belief about entitlement; verification is unknown.",
        )
    ]
    repair.Initial.model_validate(raw)
    result = repair.assess_initial(
        public, raw, sealed_target=controls.target(public, mode="eligibility")
    )
    assert result["answer"] == "abstain" and result["errors"] == [], result
    assert result["after"]["finding"] == "OPEN", result
    assert result["reported_claims"] == raw["reported_claims"]
    assert not result.get("certificate")


def test_irrelevant_narrative_can_be_omitted_without_inventing_query_links():
    public = dict(
        id="unused-narrative-control",
        policy_text="Members may reserve the meeting room.",
        scenario="I am a member. I enjoy birdwatching and I ride a bicycle.",
        question="May I reserve the meeting room?",
    )
    raw = controls.initial(
        public,
        [
            controls.declaration("member"),
            controls.declaration("enjoys_birdwatching"),
            controls.declaration("rides_bicycle"),
            controls.declaration("may_reserve", "decision"),
        ],
        [
            controls.rule(
                "member_permission",
                controls.implies(controls.ref("member"), controls.ref("may_reserve")),
                public,
            )
        ],
        [controls.observation("member", public)],
        [("answer", controls.ref("may_reserve"))],
    )
    target = controls.target(public, mode="permission")
    repair.Initial.model_validate(raw)
    relevant = repair.assess_initial(public, raw, sealed_target=target)
    assert relevant["answer"] == "yes" and relevant["applied"] and relevant["errors"] == [], (
        relevant
    )

    # This grouped disconnected observation mirrors the rejected authoring shape;
    # no artificial source rule is added to connect these facts to permission.
    disconnected = copy.deepcopy(raw)
    disconnected["observations"].append(
        dict(
            origin="external_fact",
            assertion=booking.both(
                controls.ref("enjoys_birdwatching"), controls.ref("rides_bicycle")
            ),
            evidence=[controls.quote("scenario", "I enjoy birdwatching and I ride a bicycle.")],
            interpretation="These narrative facts are unrelated to the room reservation rule.",
        )
    )
    repair.Initial.model_validate(disconnected)
    rejected = repair.assess_initial(public, disconnected, sealed_target=target)
    assert rejected["answer"] == "abstain" and not rejected["applied"], rejected
    assert "new observations must connect to the live query component" in rejected["errors"]
    assert not rejected.get("certificate")


def test_explicit_approval_letter_content_can_support_a_source_bound_approval():
    public = dict(
        id="approval-letter-control",
        policy_text="An award letter from the panel stating that a grant is approved confirms approval of that grant.",
        scenario="I received an award letter from the panel stating that my grant is approved.",
        question="Has my grant been approved?",
    )
    raw = controls.initial(
        public,
        [
            controls.declaration("panel_letter_confirms_grant"),
            controls.declaration("grant_approved", "decision"),
        ],
        [
            controls.rule(
                "letter_confirms_approval",
                controls.implies(
                    controls.ref("panel_letter_confirms_grant"), controls.ref("grant_approved")
                ),
                public,
            )
        ],
        [controls.observation("panel_letter_confirms_grant", public)],
        [("answer", controls.ref("grant_approved"))],
    )
    target = controls.target(public, mode="approved_outcome")
    repair.Initial.model_validate(raw)
    result = repair.assess_initial(public, raw, sealed_target=target)
    assert result["answer"] == "yes" and result["applied"] and result["errors"] == [], result
    repair.verify_certificate(public, result["candidate"], target, result["certificate"])

    # Mere delivery of an unspecified letter supplies neither approval content
    # nor its opposite. The missing content remains unobserved in this encoding.
    unknown_public = dict(public, scenario="I received a letter from the panel.")
    unknown = copy.deepcopy(raw)
    unknown["observations"] = []
    unknown["uncertainties"] = [controls.missing(["panel_letter_confirms_grant"], unknown_public)]
    withheld = repair.assess_initial(
        unknown_public,
        unknown,
        sealed_target=controls.target(unknown_public, mode="approved_outcome"),
    )
    assert withheld["answer"] == "abstain" and withheld["errors"] == [], withheld
    assert withheld["after"]["finding"] == "OPEN" and not withheld.get("certificate"), withheld


def test_initial_authoring_change_does_not_change_v36_semantic_policy_identity():
    assert repair.core.validation_policy_identity() == previous.core.validation_policy_identity()
    assert repair.core.POLICY == previous.core.POLICY


def test_same_authored_bytes_have_same_semantic_outcome_in_v36_and_v37():
    patch = prior.proposal()
    raw = {k: patch[k] for k in ("rules", "observations", "queries", "outputs", "interpretation")}
    raw.update(action="initial", declarations=booking.parent()["declarations"])
    old = previous.assess_initial(booking.PUBLIC, raw, sealed_target=prior.sealed())
    new = repair.assess_initial(booking.PUBLIC, raw, sealed_target=prior.sealed())
    assert (old["answer"], old["applied"], old["candidate"]) == (
        new["answer"],
        new["applied"],
        new["candidate"],
    )

    public, open_raw = need_not_fixture(include_unrelated_restriction=True)
    capsule = controls.target(public, mode="permission")
    old_open = previous.assess_initial(public, open_raw, sealed_target=capsule)
    new_open = repair.assess_initial(public, open_raw, sealed_target=capsule)
    assert old_open["answer"] == new_open["answer"] == "abstain"
    assert old_open.get("applied") == new_open.get("applied")
