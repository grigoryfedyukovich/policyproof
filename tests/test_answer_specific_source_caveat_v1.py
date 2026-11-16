"""Provider-free controls for the opt-in neutral source-caveat presentation."""

import copy

import pytest
from test_answer_specific_original_target_v353 import _custom_bundle

from bench import answer_specific_source_caveat_v1 as S


def test_presentation_is_opt_in_candidate_blind_and_preserves_v353_request():
    _, _, base = _custom_bundle(ordinary=2, answer="yes")
    frozen = copy.deepcopy(base)
    presentation = S.prepare_presentation(base)

    assert base == frozen
    assert presentation["profile"] == S.PROFILE
    assert presentation["base_v353_request_sha256"] == base["request_sha256"]
    assert [row["notice_id"] for row in presentation["notices"]] == ["a000", "a001"]
    assert all(row["code_owned_predicate_id"] for row in presentation["notices"])
    assert all(row["policy_evidence_ids"] for row in presentation["notices"])
    assert all(row["context_evidence_ids"] for row in presentation["notices"])
    visible = S.candidate_blind_view(presentation)
    assert "frozen_candidate" not in visible
    assert "candidate_sha256" not in visible
    assert "proposal_raw_sha256" not in visible
    S.verify_presentation(presentation, base)


def test_all_source_notices_remain_visible_including_exception_and_scope_slots():
    _, _, base = _custom_bundle(ordinary=1, activations=1, overrides=1, answer="yes")
    presentation = S.prepare_presentation(base)

    assert [row["notice_id"] for row in presentation["notices"]] == ["a000", "a001", "a002"]
    assert {row["compiler_role"] for row in presentation["notices"]} == {
        "ordinary_prerequisite",
        "exception_activation",
        "exception_override",
    }
    assert presentation["presentation_sha256"]


def test_text_role_predicate_citation_and_hash_tampering_are_rejected():
    _, _, base = _custom_bundle(ordinary=1, answer="yes")
    presentation = S.prepare_presentation(base)

    for field, value in (
        ("description", "changed notice text"),
        ("compiler_role", "other_substantive_condition"),
        ("code_owned_predicate_id", "changed-predicate"),
    ):
        changed = copy.deepcopy(presentation)
        changed["notices"][0][field] = value
        with pytest.raises(ValueError):
            S.verify_presentation(changed, base)

    changed = copy.deepcopy(presentation)
    changed["notices"][0]["policy_evidence_ids"] = changed["notices"][0][
        "context_evidence_ids"
    ]
    with pytest.raises(ValueError):
        S.verify_presentation(changed, base)

    changed = copy.deepcopy(presentation)
    changed["presentation_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        S.verify_presentation(changed, base)
