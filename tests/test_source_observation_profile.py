"""Native solver controls for scoped observations and frozen repair feedback."""

import copy

import pytest
import test_source_condition_contract_v2 as fixture

from bench import source_observation_profile as profile


def case():
    public, target, source, parent, sealed, cites = fixture.media_case(
        source_issue=fixture.additional_issue()
    )
    parent["declarations"].append(fixture.fixture.declaration("only_books"))
    sealed["contract"]["predicates"].append(
        dict(
            predicate_id="books",
            symbol_id="only_books",
            role="fact",
            sort="Bool",
            interpretation="The parcel contains only books.",
            source_quote_ids=[cites["scenario"]],
            parent_presence="required",
        )
    )
    contract = profile.native.contracts.seal_contract(
        public, target, parent, source, sealed["contract"]
    )
    rule_predicates = contract["contract"]["predicates"]
    obs = dict(
        predicates=[p for p in rule_predicates if p["role"] == "fact"],
        observation_checks=[
            dict(
                check_id=cid,
                expression=expression,
                expectation=expected,
                predicate_ids=pids,
                source_quote_ids=[cites["scenario"]],
                interpretation=cid,
            )
            for cid, expression, expected, pids in [
                ("game", fixture.fixture.ref("video_game"), "entailed", ["video_game"]),
                (
                    "not_books",
                    fixture.fixture.neg(fixture.fixture.ref("only_books")),
                    "entailed",
                    ["books"],
                ),
                (
                    "advertising_unknown",
                    fixture.fixture.ref("advertising"),
                    "undetermined",
                    ["advertising"],
                ),
            ]
        ],
        required_uncertainties=[
            dict(
                check_id="advertising_missing",
                predicate_ids=["advertising"],
                missingness="not_supplied",
                source_quote_ids=[cites["scenario"]],
                interpretation="Unknown advertising.",
            )
        ],
        source_interpretation="Synthetic observation scope control.",
    )
    sealed_obs = profile.observations.seal_contract(public, target, parent, source, obs)
    facts = [
        dict(
            origin="external_fact",
            assertion=fixture.fixture.ref("video_game"),
            evidence=[dict(source="scenario", quote=public["scenario"])],
            interpretation="The parcel contains a game.",
        )
    ]
    unknowns = [
        dict(
            kind="primitive_fact",
            uncertainty_id="advertising_unknown",
            affected_symbol_ids=["advertising"],
            missingness="not_supplied",
            issue="Advertising is unknown.",
            context=[dict(source="scenario", quote=public["scenario"])],
            policy_context=[dict(source="policy_text", quote=public["policy_text"])],
        )
    ]
    return public, target, source, parent, contract, sealed_obs, facts, unknowns


def seal(values, reviews=None):
    public, target, _, parent, contract, original, *_ = values
    return profile.seal_profile(
        public,
        target,
        parent,
        contract,
        original,
        reviews
        if reviews is not None
        else [dict(check_id="not_books", reason="Outside frozen target/source dependencies.")],
    )


def qualify(values, scoped, facts=None, candidate=None):
    public, target, _, parent, contract, _, original_facts, unknowns = values
    return profile.qualify(
        public,
        target,
        parent,
        contract,
        scoped,
        candidate or parent,
        original_facts if facts is None else facts,
        unknowns,
    )


@pytest.mark.parametrize(
    "value,state,status",
    [
        (None, "unobserved", "qualified"),
        (False, "established", "qualified"),
        (True, "contradicted", "blocked"),
    ],
)
def test_supplementary_missing_and_true_are_allowed_but_contradiction_blocks(value, state, status):
    values = case()
    scoped = seal(values)
    facts = copy.deepcopy(values[-2])
    if value is not None:
        facts.append(
            dict(
                origin="external_fact",
                assertion=(
                    fixture.fixture.ref("only_books")
                    if value
                    else fixture.fixture.neg(fixture.fixture.ref("only_books"))
                ),
                evidence=[dict(source="scenario", quote=values[0]["scenario"])],
                interpretation="Synthetic explicit book assertion.",
            )
        )
    result = qualify(values, scoped, facts)
    assert result["status"] == status
    assert result["supplementary_checks"][0]["state"] == state


def test_source_and_uncertainty_dependencies_cannot_be_demoted():
    values = case()
    for check in ("game", "advertising_unknown"):
        with pytest.raises(ValueError):
            seal(values, [dict(check_id=check, reason="Attempted weakening.")])


def test_rules_cannot_establish_supplementary_observation():
    values = case()
    candidate = copy.deepcopy(values[3])
    candidate["rules"].append(
        dict(
            rule_id="invented_books_fact",
            assertion=fixture.fixture.neg(fixture.fixture.ref("only_books")),
            evidence=[],
        )
    )
    result = qualify(values, seal(values), candidate=candidate)
    assert result["supplementary_checks"][0]["state"] == "unobserved"


def test_missing_required_observation_still_blocks():
    values = case()
    result = qualify(values, seal(values), facts=[])
    assert result["status"] == "blocked"
    assert "observation:game:entailed" in result["blocking_reasons"]


def test_inconsistent_ledger_still_blocks():
    values = case()
    facts = copy.deepcopy(values[-2])
    bad = copy.deepcopy(facts[0])
    bad["assertion"] = fixture.fixture.neg(bad["assertion"])
    facts.append(bad)
    assert qualify(values, seal(values), facts)["status"] == "blocked"


def prepared(tmp_path, *, omit_game=False, contradict_books=False, supplementary=True):
    values = case()
    public, target, _, parent, contract, original, facts, unknowns = values
    n = profile.native.historical

    def write(name, value):
        path = tmp_path / name
        profile.v1._write(path, profile.canonical(value))
        return path

    public_path = write("public.json", public)
    target_path = write("target.json", target)
    initial = tmp_path / "initial"
    n.prepare(
        public_path,
        None,
        target_path,
        initial,
        development=True,
        requested_model="synthetic-unit-control",
    )
    if omit_game:
        facts = []
        unknowns.append(
            dict(
                kind="primitive_fact",
                uncertainty_id="game_missing",
                affected_symbol_ids=["video_game"],
                missingness="not_supplied",
                issue="Synthetic omission despite a stated source fact.",
                context=[dict(source="scenario", quote=public["scenario"])],
                policy_context=[dict(source="policy_text", quote=public["policy_text"])],
            )
        )
    if contradict_books:
        facts.append(
            dict(
                origin="external_fact",
                assertion=fixture.fixture.ref("only_books"),
                evidence=[dict(source="scenario", quote=public["scenario"])],
                interpretation="Synthetic contradictory book observation.",
            )
        )
    raw = dict(
        action="initial",
        declarations=parent["declarations"],
        rules=[
            dict(
                rule_id="game_exclusion",
                assertion=fixture.fixture.implies(
                    fixture.fixture.ref("eligible"),
                    fixture.fixture.neg(fixture.fixture.ref("video_game")),
                ),
                evidence=[dict(source="policy_text", quote=public["policy_text"])],
            )
        ],
        observations=facts,
        queries=[dict(part_id="answer", affirmative_query=fixture.fixture.ref("eligible"))],
        outputs=["eligible"],
        interpretation="Authored unit control.",
        uncertainties=unknowns,
    )
    profile.v1._write(initial / "response.json", profile.canonical(raw))
    result = n.collect(initial)
    assert result.get("candidate") and not result.get("errors"), result
    parent = result["candidate"]
    parent_path = write("parent.json", parent)
    source = profile.native._source_request(public, target)
    contract = profile.native.contracts.seal_contract(
        public, target, parent, source, contract["contract"]
    )
    original = profile.observations.seal_contract(
        public, target, parent, source, original["contract"]
    )
    scoped = profile.seal_profile(
        public,
        target,
        parent,
        contract,
        original,
        [dict(check_id="not_books", reason="Audited supplementary fact.")] if supplementary else [],
    )
    contract_path = write("contract.json", contract)
    scope_path = write("profile.json", scoped)
    out = tmp_path / "repair"
    profile.prepare(
        public_path,
        parent_path,
        target_path,
        contract_path,
        scope_path,
        out,
        initial_job=initial,
        requested_model="synthetic-unit-control",
        development=True,
    )
    return out, public, target, parent


def test_real_prepare_collect_and_certificate_replay(tmp_path):
    out, public, target, parent = prepared(tmp_path)
    request = profile._read(out / "request.json")
    reg = profile._read(out / "registration.json")
    assert reg["request_bytes_sha256"] == profile._sha(out / "request.json")
    assert request["payload"]["source_repair_feedback"]["source_repair_agenda"] == []
    assert not {"reference", "expected_answer", "private_labels"} & request["payload"].keys()
    reply = dict(
        action="edit",
        intent="retain",
        defect_kind="none",
        reason="Keep the supported categorical exclusion.",
    )
    profile.v1._write(out / "response.json", profile.canonical(reply))
    result = profile.collect(out)
    assert result["answer"] == "no" and result.get("certificate"), result
    profile.verify_certificate(public, result["candidate"], target, result["certificate"])
    with pytest.raises(ValueError, match="revoked"):
        profile.verify_certificate(
            public,
            result["candidate"],
            target,
            result["certificate"],
            revoked=[result["certificate"]["sha256"]],
        )
    assert profile.collect(out) == result
    forged = copy.deepcopy(result["certificate"])
    forged["body"]["observation_qualification"]["supplementary_checks"][0]["state"] = "invented"
    forged["sha256"] = profile.digest(forged["body"])
    with pytest.raises(ValueError):
        profile.verify_certificate(public, parent, target, forged)


def test_feedback_tamper_is_rejected_even_with_fresh_request_hash(tmp_path):
    out, *_ = prepared(tmp_path)
    request = profile._read(out / "request.json")
    reg = profile._read(out / "registration.json")
    request["payload"]["source_repair_feedback"]["source_repair_agenda"] = [
        dict(check_id="invented")
    ]
    request["request_sha256"] = profile.digest(
        {k: v for k, v in request.items() if k != "request_sha256"}
    )
    raw = profile.canonical(request)
    reg["request_bytes_sha256"] = profile.hashlib.sha256(raw).hexdigest()
    for d in (out, out / "native"):
        (d / "request.json").write_bytes(raw)
        (d / "registration.json").write_bytes(profile.canonical(reg))
    profile.v1._write(
        out / "response.json",
        profile.canonical(dict(action="edit", intent="retain", defect_kind="none", reason="Test.")),
    )
    with pytest.raises(ValueError, match="feedback differs"):
        profile.collect(out)


def test_missing_source_fact_is_explicit_in_frozen_feedback(tmp_path):
    out, *_ = prepared(tmp_path, omit_game=True)
    request = profile._read(out / "request.json")
    agenda = request["payload"]["source_repair_feedback"]["source_repair_agenda"]
    check = next(x for x in agenda if x["check_id"] == "observation:game:entailed")
    assert (check["expected"], check["observed"]) == ("unsat", "sat")
    assert check["predicate_ids"] == ["video_game"] and check["source_quote_ids"]


def test_unreviewed_disconnected_requirement_stops_before_dispatch(tmp_path):
    with pytest.raises(ValueError, match="source-scope review"):
        prepared(tmp_path, supplementary=False)
    assert not (tmp_path / "repair").exists()


def test_native_binary_is_withheld_when_supplementary_fact_is_contradicted(tmp_path):
    out, *_ = prepared(tmp_path, contradict_books=True)
    profile.v1._write(
        out / "response.json",
        profile.canonical(
            dict(
                action="edit", intent="retain", defect_kind="none", reason="Keep the native result."
            )
        ),
    )
    result = profile.collect(out)
    assert result["native_certificate"]
    assert result["answer"] == "abstain" and "certificate" not in result
    assert result["disposition"] == "OBSERVATION_PROFILE_BLOCKED"
    assert (
        result["profile_observation_qualification"]["supplementary_checks"][0]["state"]
        == "contradicted"
    )


def test_first_capture_cannot_be_replaced_after_collection(tmp_path):
    out, *_ = prepared(tmp_path)
    original = profile.canonical(
        dict(action="edit", intent="retain", defect_kind="none", reason="Keep.")
    )
    profile.v1._write(out / "response.json", original)
    profile.collect(out)
    (out / "response.json").write_bytes(original + b"\n")
    with pytest.raises(ValueError, match="binding changed"):
        profile.collect(out)
    assert (out / "captured-response.json").read_bytes() == original
