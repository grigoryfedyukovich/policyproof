"""The smoke's source-domain failure is visible in schemas, with no old mutation."""

import copy

import pytest
import test_commitment_repair_v3 as fixture

from bench import commitment_repair_v3 as old
from bench import commitment_repair_v31 as new


def test_schema_domains_are_specific_to_evidence_slot():
    schema = new.RepairReply.model_json_schema()
    new.check_schema(schema)
    defs = schema["$defs"]
    assert defs["QuestionQuote"]["properties"]["source"]["const"] == "question"
    assert defs["PolicyQuote"]["properties"]["source"]["const"] == "policy_text"
    assert set(defs["ObservationQuote"]["properties"]["source"]["enum"]) == {"question", "scenario"}


@pytest.mark.parametrize("slot", ["formula_question", "target_question", "observation", "rule"])
def test_wrong_source_is_rejected_at_authored_schema_boundary(slot):
    raw = fixture.proposal()
    cite = fixture.quote("scenario")
    if slot == "formula_question":
        raw["formula"]["question_evidence"] = [cite]
    if slot == "target_question":
        raw["target"]["question_evidence"] = [cite]
    if slot == "observation":
        raw["observations"][0]["evidence"] = [fixture.quote("policy_text")]
    if slot == "rule":
        raw["formula"]["rules"][0]["evidence"] = [cite]
    with pytest.raises(ValueError):
        new.RepairReply.model_validate(raw)
    result = new.assess(fixture.fixture.PUBLIC, fixture.fixture.parent(), raw)
    assert not result["applied"] and result["answer"] == "abstain"


def test_valid_semantics_and_quote_location_remain_supported():
    raw = fixture.proposal()
    before = copy.deepcopy(raw)
    result = new.assess(fixture.fixture.PUBLIC, fixture.fixture.parent(), raw)
    assert result["applied"] and result["answer"] == "yes"
    assert result["protocol"] == new.PROTOCOL and raw == before
    assert result["transition_receipt"]["prior_disposition"] == "retained"


def test_private_adapter_does_not_mutate_historical_v3_import():
    assert old.PROTOCOL == "quote-authored-commitment-repair-v3"
    assert old.RepairReply is not new.RepairReply
    raw = fixture.proposal()
    raw["formula"]["question_evidence"] = [fixture.quote("scenario")]
    old.RepairReply.model_validate(raw)  # Historical shape still parses as before.
    with pytest.raises(ValueError):
        new.RepairReply.model_validate(raw)
