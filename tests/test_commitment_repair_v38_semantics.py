"""Conjunction linkage controls; no model calls or historical-profile changes."""

import copy

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v33 as previous
import test_commitment_repair_v34_controls as controls
import test_commitment_repair_v36 as numeric

from bench import commitment_repair_v36_semantics as historical
from bench import commitment_repair_v38_semantics as repair

PUBLIC = dict(
    id="conjunction-linkage-control",
    policy_text="Members may reserve the room.",
    scenario="I am a member. The sky is clear. My bag is red. I ride a bicycle.",
    question="May I reserve the room?",
)


def observation(assertion):
    return dict(
        origin="external_fact",
        assertion=assertion,
        evidence=[controls.quote("scenario", PUBLIC["scenario"])],
        interpretation="The listed circumstances are supplied by the scenario.",
    )


def initial(shape="grouped"):
    terms = [controls.ref(s) for s in ("member", "clear_sky", "red_bag")]
    assertions = {
        "grouped": [booking.both(*terms)],
        "nested": [booking.both(terms[0], booking.both(terms[1], terms[2]))],
        "reordered": [booking.both(*reversed(terms))],
        "split": terms,
    }[shape]
    return controls.initial(
        PUBLIC,
        [controls.declaration(s) for s in ("member", "clear_sky", "red_bag", "rides_bicycle")]
        + [controls.declaration("may_reserve", "decision")],
        [
            controls.rule(
                "member_permission",
                controls.implies(controls.ref("member"), controls.ref("may_reserve")),
                PUBLIC,
            )
        ],
        [observation(a) for a in assertions],
        [("answer", controls.ref("may_reserve"))],
    )


def capsule():
    return controls.target(PUBLIC, mode="permission")


def assess_initial(raw=None):
    return repair.assess_initial(PUBLIC, raw or initial(), sealed_target=capsule())


def patch(raw):
    return dict(
        action="patch",
        intent="retain",
        defect_kind="none",
        reason="Validate the complete cited ledger.",
        **{
            key: copy.deepcopy(raw[key])
            for key in ("rules", "observations", "queries", "outputs", "interpretation")
        },
    )


def normalized_observations(raw):
    return [
        repair.Fact.model_validate(item).model_dump(mode="json", exclude={"origin"})
        for item in raw["observations"]
    ]


@pytest.mark.parametrize("shape", ["grouped", "nested", "reordered", "split"])
def test_equivalent_initial_groupings_preserve_owned_ledger_and_replay(shape):
    raw = initial(shape)
    original = copy.deepcopy(raw)
    result = assess_initial(raw)
    assert result["answer"] == "yes" and result["applied"] and not result["errors"], result
    assert raw == original
    observations = normalized_observations(raw)
    assert result["observations"] == observations
    receipt = result["observation_projection_receipt"]
    assert receipt["original_observations_sha256"] == repair.digest(observations)
    assert len(receipt["entries"]) == len(observations)
    assert sum(len(entry["projected_indices"]) for entry in receipt["entries"]) == 3
    assert set(repair.v1.atoms(result["candidate"]["premise"])) == {
        repair.v1.fact_id(controls.ref(s)) for s in ("member", "clear_sky", "red_bag")
    }
    certificate = result["certificate"]
    assert certificate["body"]["observations"] == observations
    assert certificate["body"]["observation_projection_receipt"] == receipt
    replay = repair.verify_certificate(PUBLIC, result["candidate"], capsule(), certificate)
    assert replay["answer"] == "yes" and replay["observations"] == observations


def test_historical_grouping_behavior_and_source_identity_remain_distinct():
    old = historical.assess_initial(PUBLIC, initial(), sealed_target=capsule())
    assert old["answer"] == "abstain" and not old.get("certificate")
    assert "new observations must connect" in old["errors"][0]
    old_split = historical.assess_initial(PUBLIC, initial("split"), sealed_target=capsule())
    assert old_split["answer"] == "yes"
    old_identity, new_identity = historical.source_identity(), repair.source_identity()
    assert all(new_identity["files"][key] == value for key, value in old_identity["files"].items())
    assert (
        repair.validation_policy_identity()["policy_id"]
        == "conjunctive-observation-atom-linkage-v1"
    )
    for field in (
        "allow_unused_numeric_full_sort",
        "full_sort_domain_kind",
        "full_sort_qualification",
    ):
        assert (
            repair.validation_policy_identity()[field]
            == historical.validation_policy_identity()[field]
        )
    with pytest.raises(ValueError, match="binding changed"):
        repair.verify_certificate(
            PUBLIC, old_split["candidate"], capsule(), old_split["certificate"]
        )


def test_overlapping_groups_retain_both_provenance_units():
    raw = initial()
    repeated = observation(controls.ref("member"))
    repeated["evidence"] = [controls.quote("scenario", "I am a member.")]
    repeated["interpretation"] = "The separately cited membership observation is retained."
    raw["observations"].append(repeated)
    result = assess_initial(raw)
    assert result["answer"] == "yes" and result["applied"] and not result["errors"], result
    assert result["observations"] == normalized_observations(raw)
    entries = result["observation_projection_receipt"]["entries"]
    assert len(entries) == 2
    assert entries[1]["atom_sha256"][0] in entries[0]["atom_sha256"]
    assert entries[0]["evidence_sha256"] != entries[1]["evidence_sha256"]
    repair.verify_certificate(PUBLIC, result["candidate"], capsule(), result["certificate"])


@pytest.mark.parametrize("shape", ["alone", "mixed", "nested"])
def test_new_disconnected_atom_cannot_hide_among_retained_atoms(shape):
    first = assess_initial()
    proposal = patch(initial())
    fresh = controls.ref("rides_bicycle")
    if shape == "alone":
        proposal["observations"].append(observation(fresh))
    else:
        old = proposal["observations"][0]["assertion"]
        proposal["observations"][0]["assertion"] = booking.both(
            old, booking.both(fresh, controls.ref("member")) if shape == "nested" else fresh
        )
    result = repair.assess(PUBLIC, first["candidate"], proposal, sealed_target=capsule())
    assert result["answer"] == "abstain" and not result.get("certificate"), result
    assert "new observations must connect" in result["errors"][0]


def test_new_live_fact_can_join_old_disconnected_facts_without_losing_provenance():
    raw = numeric.base_initial()
    raw["declarations"].append(controls.declaration("clear_sky"))
    raw["observations"] = [
        dict(
            raw["observations"][0],
            assertion=booking.both(controls.ref("member"), controls.ref("clear_sky")),
            evidence=[controls.quote("scenario", booking.PUBLIC["scenario"])],
        )
    ]
    first = repair.assess_initial(booking.PUBLIC, raw, sealed_target=previous.sealed())
    assert first["answer"] == "abstain" and first.get("candidate"), first
    proposal = patch(raw)
    proposal["observations"][0]["assertion"] = booking.both(
        proposal["observations"][0]["assertion"], controls.ref("current")
    )
    proposal["observations"][0]["evidence"].append(controls.quote("question", "my current card"))
    result = repair.assess(
        booking.PUBLIC, first["candidate"], proposal, sealed_target=previous.sealed()
    )
    assert result["answer"] == "yes" and result["applied"], result
    assert len(result["observations"]) == 1
    assert all(value == "unsat" for value in result["fact_retention_checks"].values())


@pytest.mark.parametrize(
    "assertion",
    [
        dict(op="or", args=[controls.ref("clear_sky"), controls.ref("red_bag")]),
        controls.neg(booking.both(controls.ref("clear_sky"), controls.ref("red_bag"))),
        controls.implies(controls.ref("clear_sky"), controls.ref("red_bag")),
    ],
    ids=["or", "negated_conjunction", "implication"],
)
def test_nonconjunctive_observation_does_not_assert_its_subexpressions(assertion):
    raw = initial()
    raw["observations"] = [observation(assertion)]
    raw["rules"][0]["assertion"] = controls.implies(
        controls.ref("clear_sky"), controls.ref("may_reserve")
    )
    result = assess_initial(raw)
    assert result["answer"] == "abstain" and not result.get("certificate"), result
    assert result["after"]["finding"] == "OPEN" and not result["errors"]
    entries = result["observation_projection_receipt"]["entries"]
    assert entries[0]["atom_sha256"] == [repair.v1.fact_id(assertion)]
    assert result["observations"] == normalized_observations(raw)


@pytest.mark.parametrize(
    "defect", ["decision", "bad_quote", "wrong_source", "contradiction", "constant"]
)
def test_projection_does_not_bypass_roles_provenance_or_global_consistency(defect):
    raw = initial()
    if defect == "decision":
        raw["observations"][0]["assertion"]["args"].append(controls.ref("may_reserve"))
    elif defect == "bad_quote":
        raw["observations"][0]["evidence"][0]["quote"] = "Invented observation."
    elif defect == "wrong_source":
        raw["observations"][0]["evidence"] = [controls.quote("policy_text", PUBLIC["policy_text"])]
    elif defect == "contradiction":
        raw["observations"][0]["assertion"]["args"].append(controls.neg(controls.ref("clear_sky")))
    else:
        raw["observations"] = [observation(dict(op="bool", bool_value=True))]
    result = assess_initial(raw)
    assert result["answer"] == "abstain" and not result.get("certificate"), result
    assert result["errors"]
    if defect == "contradiction":
        assert result["after"]["joint"]["status"] == "unsat"
        assert "global premises" in result["errors"][0]


def test_grouped_fact_removal_needs_exact_owned_withdrawal():
    first = assess_initial()
    parent = first["candidate"]
    proposal = patch(initial())
    proposal["observations"][0]["assertion"] = booking.both(
        controls.ref("member"), controls.ref("red_bag")
    )
    rejected = repair.assess(PUBLIC, parent, proposal, sealed_target=capsule())
    assert rejected["answer"] == "abstain" and rejected["errors"]
    prior_id = next(
        item["prior_fact_id"]
        for item in repair.old._inventory(parent)["prior_facts"]
        if repair.v1.refs(item["assertion"]) == {"clear_sky"}
    )
    evidence = [controls.quote("scenario", PUBLIC["scenario"])]
    proposal.update(
        intent="correct",
        defect_kind="observation_support",
        evidence=evidence,
        withdrawals=[
            dict(
                prior_fact_id=prior_id,
                reason="Withdraw the reviewed circumstance.",
                evidence=evidence,
            )
        ],
    )
    corrected = repair.assess(PUBLIC, parent, proposal, sealed_target=capsule())
    assert corrected["answer"] == "yes" and corrected["applied"], corrected
    assert repair.v1.fact_id(controls.ref("clear_sky")) not in repair.v1.atoms(
        corrected["candidate"]["premise"]
    )
    proposal["withdrawals"][0]["prior_fact_id"] = "0" * 64
    foreign = repair.assess(PUBLIC, parent, proposal, sealed_target=capsule())
    assert foreign["answer"] == "abstain" and not foreign.get("certificate")


def test_original_group_entry_id_remains_the_only_validated_fact_authority():
    first = assess_initial()
    parent, certificate = first["candidate"], first["certificate"]
    proposal = patch(initial())
    proposal["observations"] = [
        dict(origin="validated_parent_fact", fact_id=repair._fact_id(parent, fact))
        for fact in first["observations"]
    ]
    result = repair.assess(
        PUBLIC, parent, proposal, sealed_target=capsule(), certificate=certificate
    )
    assert result["answer"] == "yes" and result["applied"]
    assert result["observations"] == first["observations"]
    proposal["observations"][0]["fact_id"] = first["observation_projection_receipt"]["entries"][0][
        "atom_sha256"
    ][0]
    bad = repair.assess(PUBLIC, parent, proposal, sealed_target=capsule(), certificate=certificate)
    assert not bad["newly_validated"] and bad["errors"]
    assert bad["answer_origin"] == "parent_preserved"
    assert bad["certificate"] == certificate


@pytest.mark.parametrize(
    "field",
    [
        "observation_projection_receipt",
        "observations",
        "validation_policy",
        "source_identity",
        "target_sha256",
    ],
)
def test_certificate_rehashed_metadata_tampering_fails_replay(field):
    first = assess_initial()
    certificate = copy.deepcopy(first["certificate"])
    if field == "observations":
        certificate["body"][field][0]["evidence"][0]["quote"] = "Invented quote."
    else:
        certificate["body"][field] = {} if field != "target_sha256" else "0" * 64
    certificate["sha256"] = repair.digest(certificate["body"])
    with pytest.raises(ValueError):
        repair.verify_certificate(PUBLIC, first["candidate"], capsule(), certificate)


def test_retention_and_failed_successor_preserve_original_certificate_ledger():
    first = assess_initial()
    certificate, parent = first["certificate"], first["candidate"]
    retained = repair.assess(
        PUBLIC,
        parent,
        dict(action="retain", certificate_sha256=certificate["sha256"]),
        sealed_target=capsule(),
        certificate=certificate,
    )
    assert retained["observations"] == first["observations"]
    assert retained["observation_projection_receipt"] == first["observation_projection_receipt"]
    proposal = patch(initial())
    proposal["observations"].append(observation(controls.ref("rides_bicycle")))
    failed = repair.assess(
        PUBLIC, parent, proposal, sealed_target=capsule(), certificate=certificate
    )
    assert failed["answer_origin"] == "parent_preserved" and not failed["newly_validated"]
    assert failed["observations"] == first["observations"]
    assert failed["observation_projection_receipt"] == first["observation_projection_receipt"]
    assert (
        failed["attempted_observation_projection_receipt"]
        != failed["observation_projection_receipt"]
    )
    revoked = repair.assess(
        PUBLIC,
        parent,
        certificate["body"]["recipe"],
        sealed_target=capsule(),
        revoked=[certificate["sha256"]],
    )
    assert revoked["answer"] == "abstain" and not revoked.get("certificate")
    with pytest.raises(ValueError, match="suspended"):
        repair.verify_certificate(
            PUBLIC, parent, capsule(), certificate, revoked=[certificate["sha256"]]
        )


@pytest.mark.parametrize("sorts", [("Int",), ("Real",), ("Int", "Real")])
def test_numeric_uncertainty_policy_and_replay_are_unchanged(sorts):
    raw = numeric.add_unused_numeric(numeric.base_initial(), sorts)
    result = repair.assess_initial(booking.PUBLIC, raw, sealed_target=previous.sealed())
    assert result["answer"] == "yes" and result["applied"]
    receipt = result["uncertainty_receipts"][0]
    assert receipt["result"] == "irrelevant_within_encoding"
    assert receipt["domain_kind"] == "full_declared_sort"
    repair.verify_certificate(
        booking.PUBLIC, result["candidate"], previous.sealed(), result["certificate"]
    )


@pytest.mark.parametrize("kind", ["source_rule", "source_scope", "target_meaning"])
def test_projection_never_clears_semantic_uncertainty(kind):
    raw = initial()
    source = "question" if kind == "target_meaning" else "policy_text"
    uncertainty = dict(
        kind=kind,
        uncertainty_id="review",
        issue="The interpretation remains unresolved.",
        evidence=[controls.quote(source, PUBLIC[source])],
    )
    if kind == "source_rule":
        uncertainty["affected_rule_ids"] = [raw["rules"][0]["rule_id"]]
    raw["uncertainties"] = [uncertainty]
    result = assess_initial(raw)
    assert result["answer"] == "abstain" and not result.get("certificate")
    assert result["uncertainty_receipts"][0]["result"] == "unassessed"


def test_unknown_uncertainty_symbol_is_still_blocking():
    raw = initial()
    raw["uncertainties"] = [controls.missing(["undeclared"], PUBLIC)]
    result = assess_initial(raw)
    assert result["answer"] == "abstain" and not result.get("certificate")
    assert result["uncertainty_receipts"][0]["reason"] == "uncertainty names an unknown symbol"
