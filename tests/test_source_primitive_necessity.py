"""Source-first primitive necessity separation and negative-only release controls."""

from __future__ import annotations

import copy
import importlib.util
from dataclasses import replace

import pytest
from app.dsl.ast import Expr
from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_necessity as primitive

from bench import source_primitive_necessity_observation as observation

HAS_Z3 = importlib.util.find_spec("z3") is not None
needs_z3 = pytest.mark.skipif(not HAS_Z3, reason="z3 Python binding unavailable")


def make_source(policy: str, *, question: str = "Can I obtain this?") -> native.Discovery:
    target = native.TargetBinding(
        target_sha256=native.v2.text_digest("target:" + question + ":" + policy),
        output_symbol_id="answer",
        output_description=question,
        query=Expr.ref("answer"),
        program_id="source_only_target",
        stages=["acquisition"],
        question_kind="feasible_acquisition",
    )
    return native.make_source_request(
        target,
        policy_text=policy,
        citation_catalog=[dict(citation_id="policy", start=0, end=len(policy), quote=policy)],
    )


def response_body(
    source: native.Discovery,
    request: primitive.AuthoringRequest,
    *,
    measurement_id: str,
    role: str,
    unit: str,
    minimum: int | None,
    maximum: int | None,
    operator: str,
    bound: int,
    uncertainties: list[dict] | None = None,
) -> dict:
    return dict(
        protocol="source-primitive-necessity-author-v1",
        request_sha256=request.request_sha256,
        source_request_sha256=source.request_sha256,
        target_sha256=source.target.target_sha256,
        citation_catalog_sha256=source.citation_catalog_sha256,
        measurements=[
            dict(
                measurement_id=measurement_id,
                quantity_role=role,
                unit=unit,
                description="Reviewed primitive " + measurement_id,
                minimum=minimum,
                maximum=maximum,
                source_quote_ids=["policy"],
            )
        ],
        necessities=[
            dict(
                claim_id="source_bound",
                measurement_id=measurement_id,
                operator=operator,
                bound=bound,
                source_quote_ids=["policy"],
                interpretation="Direct source-backed primitive necessity.",
                unconditional=True,
            )
        ],
        uncertainties=uncertainties or [],
        interpretation="Synthetic source-first primitive necessity fixture.",
    )


def build_context(
    *,
    policy: str = "An ordinary reservation may include at most 6 people.",
    measurement_id: str = "party_size",
    role: str = "total_party_size",
    unit: str = "people",
    minimum: int | None = 1,
    maximum: int | None = None,
    operator: str = "le",
    bound: int = 6,
    uncertainties: list[dict] | None = None,
) -> primitive.Context:
    source = make_source(policy)
    request = primitive.make_authoring_request(source)
    body = response_body(
        source,
        request,
        measurement_id=measurement_id,
        role=role,
        unit=unit,
        minimum=minimum,
        maximum=maximum,
        operator=operator,
        bound=bound,
        uncertainties=uncertainties,
    )
    raw = native.canonical_bytes(body)
    freeze = primitive.materialize_authoring_reply(source, request, raw)
    return primitive.Context(
        source=source, authoring_request=request, raw_author_response=raw, freeze=freeze
    )


def approved_review(context: primitive.Context) -> bytes:
    request = primitive.make_review_request(context)
    review = primitive.Review(
        request_sha256=request.request_sha256,
        freeze_sha256=context.freeze.freeze_sha256,
        reviewed_claim_ids=tuple(sorted(n.necessity.claim_id for n in context.freeze.necessities)),
        reviewed_measurement_ids=tuple(
            sorted(m.measurement.measurement_id for m in context.freeze.measurements)
        ),
        reviewed_uncertainty_ids=tuple(
            sorted(u.uncertainty_id for u in context.freeze.uncertainties)
        ),
        unresolved_uncertainty_ids=(),
        approved=True,
        source_quote_ids=("policy",),
        findings=(),
        interpretation="Independent whole-source preservation review approved the exact bound.",
    )
    return native.canonical_bytes(review)


def declined_review(context: primitive.Context, *, unresolved: tuple[str, ...] = ()) -> bytes:
    request = primitive.make_review_request(context)
    review = primitive.Review(
        request_sha256=request.request_sha256,
        freeze_sha256=context.freeze.freeze_sha256,
        reviewed_claim_ids=tuple(sorted(n.necessity.claim_id for n in context.freeze.necessities)),
        reviewed_measurement_ids=tuple(
            sorted(m.measurement.measurement_id for m in context.freeze.measurements)
        ),
        reviewed_uncertainty_ids=tuple(
            sorted(u.uncertainty_id for u in context.freeze.uncertainties)
        ),
        unresolved_uncertainty_ids=unresolved,
        approved=False,
        source_quote_ids=("policy",),
        findings=(
            primitive.ReviewFinding(
                finding_id="possible_override",
                kind="exception_or_override",
                claim_ids=("source_bound",),
                measurement_ids=(context.freeze.measurements[0].measurement.measurement_id,),
                source_quote_ids=("policy",),
                reason="The complete source permits a possible override.",
            ),
        ),
        interpretation="Independent review declined unconditional preservation.",
    )
    return native.canonical_bytes(review)


def rehash(value: dict) -> dict:
    body = {k: v for k, v in value.items() if k != "sha256"}
    return {**body, "sha256": native.digest(body)}


def test_authoring_is_source_only_and_code_owns_target_identities(monkeypatch):
    context = build_context()
    primitive.verify_materialization(context)
    request = context.authoring_request.model_dump(mode="json")
    schema = request["response_schema"]
    assert "program_id" not in schema["properties"]
    assert "feasibility_symbol_id" not in schema["properties"]
    assert "inventory_schema" not in request
    assert "acquisition_relations" not in request
    assert context.freeze.feasibility_symbol_id.startswith("spn_feasible_")
    assert context.freeze.measurements[0].symbol_id == "spn_obs_party_size"

    def forbidden(*_args, **_kwargs):
        raise AssertionError("full acquisition graph validation must not execute")

    monkeypatch.setattr(native, "validate_parent", forbidden)
    primitive.verify_materialization(context)
    formula = primitive.compile_formula(context, {"party_size": 7})
    assert all("eligib" not in d.symbol_id for d in formula.declarations)
    assert all("route" not in r.rule_id for r in formula.rules)


def test_formula_contains_only_domains_reviewed_bounds_and_code_target_binding():
    context = build_context()
    formula = primitive.compile_formula(context, {"party_size": 7})
    ids = [r.rule_id for r in formula.rules]
    assert ids == ["spn_domain_min_party_size", "spn_necessity_source_bound", "spn_target_binding"]
    assert {d.symbol_id for d in formula.declarations} == {
        "spn_obs_party_size",
        context.freeze.feasibility_symbol_id,
        "answer",
    }
    assert formula.query == context.source.target.query
    assert formula.outputs == ("answer",)


@needs_z3
def test_capacity_violation_proves_conditional_no_without_graph():
    context = build_context()
    review = approved_review(context)
    proof = primitive.prove_case(context, {"party_size": 7}, raw_review=review)
    assert proof["mathematical_answer"] == "no"
    assert proof["source_hypothesis_qualified"]
    assert not proof["native_inventory_used"] and not proof["acquisition_graph_executed"]
    assert proof["answer"] == "abstain" and not proof["release_authority"]
    primitive.verify_case(context, proof, raw_review=review)
    decision = observation.qualify_structured_case(
        context,
        proof,
        b'{"party_size":7}',
        case_id="over_capacity",
        quantifier="all",
        raw_review=review,
    )
    assert decision["answer"] == "no" and decision["release_authority"]
    assert not decision["candidate_dispatch_authorized"]
    observation.verify_decision(context, decision, raw_review=review)


@needs_z3
@pytest.mark.parametrize("facts", [{"party_size": 6}, {"party_size": 1}, {}])
def test_at_below_or_omitted_capacity_remains_unknown(facts):
    context = build_context()
    review = approved_review(context)
    proof = primitive.prove_case(context, facts, raw_review=review)
    assert proof["mathematical_answer"] == "unknown"
    decision = observation.qualify_structured_case(
        context,
        proof,
        native.canonical_bytes(facts),
        case_id="non_denial",
        quantifier="all",
        raw_review=review,
    )
    assert decision["answer"] == "abstain" and not decision["release_authority"]


def test_total_party_zero_and_negative_are_input_errors():
    context = build_context()
    for value in (0, -1):
        with pytest.raises(native.Error, match="primitive_observation_domain"):
            primitive.validate_observations(context, {"party_size": value})


@needs_z3
def test_age_uses_its_own_domain_and_minimum_age_necessity():
    context = build_context(
        policy="A first reader ticket requires the applicant to be at least 16 years old.",
        measurement_id="age_years",
        role="age_years",
        unit="years",
        minimum=0,
        operator="ge",
        bound=16,
    )
    review = approved_review(context)
    zero = primitive.prove_case(context, {"age_years": 0}, raw_review=review)
    assert zero["mathematical_answer"] == "no"
    boundary = primitive.prove_case(context, {"age_years": 16}, raw_review=review)
    assert boundary["mathematical_answer"] == "unknown"
    assert primitive.validate_observations(context, {"age_years": 0}) == {"age_years": 0}


@pytest.mark.parametrize("role", ["age_years", "count"])
@pytest.mark.parametrize("minimum", [None, -1, 1, 16])
def test_nonnegative_measurements_cannot_omit_or_confuse_physical_minimum(role, minimum):
    with pytest.raises(ValueError, match="physical minimum 0"):
        build_context(
            measurement_id="measurement",
            role=role,
            minimum=minimum,
            maximum=130,
            operator="ge",
            bound=16,
        )


def test_age_and_count_reject_negative_input_but_signed_integer_domain_remains_valid():
    for role in ("age_years", "count"):
        context = build_context(measurement_id="measurement", role=role, minimum=0)
        with pytest.raises(native.Error, match="primitive_observation_domain"):
            primitive.validate_observations(context, {"measurement": -1})
    signed = build_context(measurement_id="signed", role="other_integer", minimum=None, maximum=130)
    assert primitive.validate_observations(signed, {"signed": -1}) == {"signed": -1}


def test_code_owned_feasibility_cannot_alias_target_output():
    source = make_source("An ordinary reservation may include at most 6 people.")
    output = "spn_feasible_" + source.target.target_sha256[:12]
    target = source.target.model_copy(update=dict(output_symbol_id=output, query=Expr.ref(output)))
    collision = native.make_source_request(
        target,
        policy_text=source.policy_text,
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
    )
    with pytest.raises(native.Error, match="primitive_identity"):
        primitive.make_authoring_request(collision)


@needs_z3
def test_possible_mature_student_override_blocks_release_even_if_math_says_no():
    context = build_context(
        policy=(
            "Applicants are normally aged 16 to 25. Mature students over 25 may also qualify "
            "under a separate exception."
        ),
        measurement_id="age_years",
        role="age_years",
        unit="years",
        minimum=0,
        operator="le",
        bound=25,
        uncertainties=[
            dict(
                uncertainty_id="mature_student_override",
                claim_ids=["source_bound"],
                source_quote_ids=["policy"],
                reason="Mature-student exception may override the ordinary age ceiling.",
            )
        ],
    )
    review = declined_review(context, unresolved=("mature_student_override",))
    proof = primitive.prove_case(context, {"age_years": 30}, raw_review=review)
    assert proof["mathematical_answer"] == "no"
    assert not proof["source_hypothesis_qualified"]
    decision = observation.qualify_structured_case(
        context,
        proof,
        b'{"age_years":30}',
        case_id="exception_block",
        quantifier="all",
        raw_review=review,
    )
    assert decision["answer"] == "abstain" and not decision["release_authority"]


def test_review_cannot_approve_while_retaining_uncertainty_or_findings():
    context = build_context(
        uncertainties=[
            dict(
                uncertainty_id="possible_override",
                claim_ids=["source_bound"],
                source_quote_ids=["policy"],
                reason="Possible override.",
            )
        ]
    )
    request = primitive.make_review_request(context)
    with pytest.raises(ValueError, match="approved primitive review"):
        primitive.Review(
            request_sha256=request.request_sha256,
            freeze_sha256=context.freeze.freeze_sha256,
            reviewed_claim_ids=("source_bound",),
            reviewed_measurement_ids=("party_size",),
            reviewed_uncertainty_ids=("possible_override",),
            unresolved_uncertainty_ids=("possible_override",),
            approved=True,
            source_quote_ids=("policy",),
            findings=(),
            interpretation="Invalid approval.",
        )


@needs_z3
@pytest.mark.parametrize("mode", ["missing", "declined"])
def test_review_is_required_for_release(mode):
    context = build_context()
    review = None if mode == "missing" else declined_review(context)
    proof = primitive.prove_case(context, {"party_size": 7}, raw_review=review)
    assert proof["mathematical_answer"] == "no"
    assert not proof["source_hypothesis_qualified"]
    decision = observation.qualify_structured_case(
        context,
        proof,
        b'{"party_size":7}',
        case_id=mode,
        quantifier="all",
        raw_review=review,
    )
    assert decision["answer"] == "abstain" and not decision["release_authority"]


@pytest.mark.parametrize(
    "mutation,match",
    [
        (lambda b: b["measurements"][0].update(source_quote_ids=["missing"]), "citation"),
        (lambda b: b.update(target_sha256="f" * 64), "binding"),
        (
            lambda b: (
                b["measurements"][0].update(measurement_id="answer"),
                b["necessities"][0].update(measurement_id="answer"),
            ),
            "identity",
        ),
        (lambda b: b.update(program_id="invented"), "extra"),
        (
            lambda b: b["necessities"][0].update(condition={"op": "bool", "bool_value": True}),
            "extra",
        ),
        (lambda b: b["measurements"][0].update(quantity_role="result"), "literal"),
    ],
)
def test_wrong_citations_target_output_alias_and_nonprimitive_shapes_reject(mutation, match):
    source = make_source("An ordinary reservation may include at most 6 people.")
    request = primitive.make_authoring_request(source)
    body = response_body(
        source,
        request,
        measurement_id="party_size",
        role="total_party_size",
        unit="people",
        minimum=1,
        maximum=None,
        operator="le",
        bound=6,
    )
    mutation(body)
    with pytest.raises((ValueError, native.Error), match=match):
        primitive.materialize_authoring_reply(source, request, native.canonical_bytes(body))


def test_duplicate_json_keys_reject_before_materialization():
    context = build_context()
    raw = context.raw_author_response
    # Inject a duplicate top-level binding key without changing any parsed semantics.
    text = raw.decode("utf-8")
    duplicate = text[:-1] + ',"target_sha256":"' + context.source.target.target_sha256 + '"}'
    with pytest.raises(ValueError, match="duplicate"):
        primitive.materialize_authoring_reply(
            context.source, context.authoring_request, duplicate.encode("utf-8")
        )


def test_changed_units_and_raw_bytes_cannot_replay_existing_freeze():
    context = build_context()
    body = primitive.AuthorResponse.model_validate_json(context.raw_author_response).model_dump(
        mode="json"
    )
    body["measurements"][0]["unit"] = "tickets"
    changed = native.canonical_bytes(body)
    changed_context = replace(context, raw_author_response=changed)
    with pytest.raises(native.Error, match="primitive_replay"):
        primitive.verify_materialization(changed_context)


@needs_z3
def test_rehashed_formula_context_and_forged_witness_edits_reject():
    context = build_context()
    review = approved_review(context)
    proof = primitive.prove_case(context, {"party_size": 7}, raw_review=review)

    mutation = copy.deepcopy(proof)
    mutation["formula"]["rules"] = mutation["formula"]["rules"][:-1]
    mutation["formula_sha256"] = native.digest(mutation["formula"])
    with pytest.raises(native.Error, match="primitive_proof_replay"):
        primitive.verify_case(context, rehash(mutation), raw_review=review)

    mutation = copy.deepcopy(proof)
    mutation["source_context_sha256"] = "f" * 64
    with pytest.raises(native.Error, match="primitive_proof_replay"):
        primitive.verify_case(context, rehash(mutation), raw_review=review)

    mutation = copy.deepcopy(proof)
    sat = next(r for r in mutation["solver_checks"] if r["status"] == "sat")
    sid = next(iter(sat["witness"]))
    value = sat["witness"][sid]
    sat["witness"][sid] = (not value) if type(value) is bool else value + 1000
    with pytest.raises(native.Error, match="primitive_witness"):
        primitive.verify_case(context, rehash(mutation), raw_review=review)


def test_review_request_binds_complete_source_and_has_no_case_inputs():
    context = build_context()
    request = primitive.make_review_request(context)
    assert request.policy_text == context.source.policy_text
    assert request.target == context.source.target
    assert request.authoring_freeze == context.freeze
    assert "complete frozen source" in request.review_contract
    dumped = request.model_dump(mode="json")
    assert "observations" not in dumped and "scenario" not in dumped


@needs_z3
def test_rehashed_decision_edit_rejects():
    context = build_context()
    review = approved_review(context)
    proof = primitive.prove_case(context, {"party_size": 7}, raw_review=review)
    decision = observation.qualify_structured_case(
        context,
        proof,
        b'{"party_size":7}',
        case_id="tamper",
        quantifier="all",
        raw_review=review,
    )
    decision["answer"] = "yes"
    with pytest.raises(native.Error, match="primitive_decision_replay"):
        observation.verify_decision(context, rehash(decision), raw_review=review)


def test_rehashed_authoring_request_review_and_source_edits_reject():
    context = build_context()
    request_raw = context.authoring_request.model_dump(mode="json")
    request_raw["author_contract"] = request_raw["author_contract"] + " changed"
    request_raw["request_sha256"] = native.digest(
        {k: v for k, v in request_raw.items() if k != "request_sha256"}
    )
    with pytest.raises(ValueError, match="author contract"):
        primitive.AuthoringRequest.model_validate(request_raw)

    review = primitive.Review.model_validate_json(approved_review(context))
    review_raw = review.model_dump(mode="json")
    review_raw["reviewed_claim_ids"] = ["source_bound", "invented_claim"]
    with pytest.raises(native.Error, match="review_coverage"):
        primitive.review_blockers(context, native.canonical_bytes(review_raw))

    changed_source = make_source(context.source.policy_text + " Added unrelated text.")
    changed_context = replace(context, source=changed_source)
    with pytest.raises((ValueError, native.Error)):
        primitive.verify_materialization(changed_context)


def test_weakened_formula_semantics_by_independent_evaluator_enumeration():
    from itertools import product

    from app.compiler.evaluator import evaluate

    def polarity_counts(context: primitive.Context, facts: dict[str, int], domain: range):
        formula = primitive.compile_formula(context, facts)
        bools = [d.symbol_id for d in formula.declarations if d.sort == "Bool"]
        ints = [d.symbol_id for d in formula.declarations if d.sort == "Int"]
        positive = negative = 0
        for bool_values in product((False, True), repeat=len(bools)):
            for int_values in product(domain, repeat=len(ints)):
                assignment = dict(zip(bools, bool_values, strict=True))
                assignment.update(dict(zip(ints, int_values, strict=True)))
                if not evaluate(formula.premise, assignment):
                    continue
                if not all(evaluate(rule.assertion, assignment) for rule in formula.rules):
                    continue
                if evaluate(formula.query, assignment):
                    positive += 1
                else:
                    negative += 1
        return positive, negative

    capacity = build_context()
    assert polarity_counts(capacity, {"party_size": 7}, range(1, 9)) == (0, 1)
    positive, negative = polarity_counts(capacity, {"party_size": 6}, range(1, 9))
    assert positive and negative

    age = build_context(
        policy="A first reader ticket requires the applicant to be at least 16 years old.",
        measurement_id="age_years",
        role="age_years",
        unit="years",
        minimum=0,
        operator="ge",
        bound=16,
    )
    assert polarity_counts(age, {"age_years": 0}, range(0, 18)) == (0, 1)
    positive, negative = polarity_counts(age, {"age_years": 16}, range(0, 18))
    assert positive and negative
