import importlib.util
import json
import sys
import zipfile
from itertools import product
from pathlib import Path

import pytest
from app.dsl.ast import Expr
from app.translation.decision import (
    Citation,
    DecisionSymbol,
    Observation,
    PublicInput,
    Situation,
    SourceRule,
    fingerprint,
)
from app.translation.direct_policy import (
    DocumentGap,
    DocumentPolicy,
    QuestionProposal,
    decide_document,
    primitive_cards,
    source_hash,
    validate_policy,
    validate_question,
)
from app.translation.direct_service import question_request, scenario_request, source_request
from app.translation.route_models import (
    DecisionContract,
    QuestionTarget,
    RouteGoal,
    TargetIdentity,
)


def example(*, action="enter", mode="determinate", condition=None, relation="sufficient"):
    text = "If accredited and not suspended, the applicant may enter."
    question = "May I enter?"
    scenario = "I am accredited. I am not suspended."
    public = PublicInput(policy_text=text, question=question, scenario=scenario)
    evidence = (Citation(start=0, end=len(text), quote=text),)
    qev = (Citation(start=0, end=len(question), quote=question),)
    symbols = tuple(
        DecisionSymbol(symbol_id=s, kind="fact", description=s, actor="applicant", object="entry")
        for s in ("accredited", "suspended")
    )
    outcome = DecisionSymbol(
        symbol_id="entry",
        kind="permission",
        description="permission to enter",
        actor="applicant",
        object="entry",
    )
    target = TargetIdentity(
        symbol_id="entry", actor="applicant", action=action, object="entry", level="permission"
    )
    condition = condition or Expr(
        op="and", args=(Expr.ref("accredited"), Expr(op="not", arg=Expr.ref("suspended")))
    )
    rule = SourceRule(
        rule_id="entry_rule",
        relation=relation,
        condition=condition,
        head=Expr.ref("entry"),
        evidence=evidence,
        interpretation=text,
    )
    policy = DocumentPolicy(
        source_sha256=source_hash(text),
        symbols=(*symbols, outcome),
        targets=(target,),
        rules=(rule,),
        interpretation=text,
    )
    goal = RouteGoal(
        symbols=(outcome,),
        query=Expr.ref("entry"),
        question_evidence=qev,
        interpretation=question,
        contract=DecisionContract(
            answer_mode=mode,
            targets=(QuestionTarget(**target.model_dump(), evidence=qev),),
            interpretation=question,
        ),
    )
    binding = QuestionProposal(
        status="supported", goal=goal, evidence=qev, reason="same asked permission"
    )
    return public, policy, binding


def observed(public, **facts):
    evidence = (Citation(start=0, end=len(public.scenario), quote=public.scenario),)
    return Situation(
        observations=tuple(
            Observation(
                assertion=Expr.ref(s) if value else Expr(op="not", arg=Expr.ref(s)),
                evidence=evidence,
                interpretation=f"explicit {s}={value}",
            )
            for s, value in facts.items()
        )
    )


@pytest.mark.parametrize(
    "action", ("enter", "claim a refund", "use the workshop", "request a licence")
)
@pytest.mark.parametrize("accredited,suspended", tuple(product((False, True), repeat=2)))
def test_same_exception_algorithm_across_actions(action, accredited, suspended):
    public, policy, binding = example(action=action)
    validate_policy(public.policy_text, policy.model_dump(mode="json"))
    validate_question(public, policy, binding.model_dump(mode="json"), answer_mode="determinate")
    result = decide_document(
        public, policy, binding, observed(public, accredited=accredited, suspended=suspended)
    )
    assert result["answer"] == ("yes" if accredited and not suspended else "abstain")
    assert result["retained_rules"] == ["entry_rule"]


def test_necessary_is_not_sufficient_and_failure_can_refute():
    public, policy, binding = example(relation="necessary", condition=Expr.ref("accredited"))
    assert (
        decide_document(public, policy, binding, observed(public, accredited=True))["answer"]
        == "abstain"
    )
    assert (
        decide_document(public, policy, binding, observed(public, accredited=False))["answer"]
        == "no"
    )


def test_unknown_alternative_cannot_veto_an_independent_proof():
    public, policy, binding = example(
        condition=Expr(op="or", args=(Expr.ref("accredited"), Expr.ref("suspended")))
    )
    assert (
        decide_document(public, policy, binding, observed(public, accredited=True))["answer"]
        == "yes"
    )


def test_conditional_requires_primitives_and_does_not_close_open_route():
    public, policy, binding = example(mode="conditional", condition=Expr.ref("accredited"))
    result = decide_document(public, policy, binding, Situation())
    assert result["answer"] == "conditional"
    assert {b["answer"] for b in result["conditional_branches"]} == {"yes"}
    assert result["conditional_branches"][0]["required_facts"] == ["v_accredited"]


def test_negative_permission_is_explicit_and_question_negation_is_preserved():
    public, policy, binding = example(condition=Expr.ref("suspended"))
    rule = policy.rules[0].model_copy(update={"head": Expr(op="not", arg=Expr.ref("entry"))})
    policy = policy.model_copy(update={"rules": (rule,)})
    result = decide_document(public, policy, binding, observed(public, suspended=True))
    assert result["answer"] == "no"
    negative = binding.model_copy(
        update={
            "goal": binding.goal.model_copy(update={"query": Expr(op="not", arg=Expr.ref("entry"))})
        }
    )
    assert (
        decide_document(public, policy, negative, observed(public, suspended=True))["answer"]
        == "yes"
    )


def test_necessary_restriction_is_joined_to_grant():
    public, policy, binding = example(condition=Expr.ref("accredited"))
    requirement = policy.rules[0].model_copy(
        update={
            "rule_id": "restriction",
            "relation": "necessary",
            "condition": Expr(op="not", arg=Expr.ref("suspended")),
        }
    )
    policy = policy.model_copy(update={"rules": (*policy.rules, requirement)})
    result = decide_document(
        public, policy, binding, observed(public, accredited=True, suspended=True)
    )
    assert result["answer"] == "no"
    assert result["verification"]["finding"] == "INVALID"


def test_derived_classification_is_calculated_not_observed():
    public, policy, binding = example(mode="conditional", condition=Expr.ref("adult"))
    age = DecisionSymbol(
        symbol_id="age",
        kind="fact",
        description="age in years",
        actor="applicant",
        object="person",
        sort="Int",
        unit="years",
    )
    adult = DecisionSymbol(
        symbol_id="adult", kind="fact", description="adult", actor="applicant", object="person"
    )
    target = TargetIdentity(
        symbol_id="adult", actor="applicant", action="is an adult", object="person", level="fact"
    )
    definition = SourceRule(
        rule_id="adult_definition",
        relation="equivalent",
        condition=Expr(op="ge", left=Expr.ref("age"), right=Expr(op="int", int_value=18)),
        head=Expr.ref("adult"),
        evidence=policy.rules[0].evidence,
        interpretation="Explicit source definition",
    )
    policy = policy.model_copy(
        update={
            "symbols": (age, adult, policy.symbols[-1]),
            "targets": (*policy.targets, target),
            "rules": (definition, *policy.rules),
        }
    )
    validate_policy(public.policy_text, policy.model_dump(mode="json"))
    assert [s.symbol_id for s in primitive_cards(policy)] == ["age"]
    result = decide_document(public, policy, binding, Situation())
    assert result["answer"] == "conditional"
    assert result["conditional_branches"][0]["required_facts"] == ["v_age"]
    assert set(result["conditional_branches"][0]["source_rule_ids"]) == {
        "entry_rule",
        "adult_definition",
    }
    with pytest.raises(ValueError, match="primitive"):
        decide_document(public, policy, binding, observed(public, adult=True))


def test_unrelated_contradiction_is_retained_and_blocks_answer():
    public, policy, binding = example(condition=Expr.boolean(True))
    other = DecisionSymbol(
        symbol_id="refund",
        kind="permission",
        actor="customer",
        object="refund",
        description="refund permission",
    )
    target = TargetIdentity(
        symbol_id="refund", actor="customer", action="claim", object="refund", level="permission"
    )
    positive = policy.rules[0].model_copy(
        update={"rule_id": "refund_yes", "head": Expr.ref("refund")}
    )
    negative = positive.model_copy(
        update={"rule_id": "refund_no", "head": Expr(op="not", arg=Expr.ref("refund"))}
    )
    policy = policy.model_copy(
        update={
            "symbols": (*policy.symbols, other),
            "targets": (*policy.targets, target),
            "rules": (*policy.rules, positive, negative),
        }
    )
    result = decide_document(public, policy, binding, Situation())
    assert result["answer"] == "abstain"
    assert result["verification"]["finding"] == "IMPOSSIBLE_PREMISES"
    assert len(result["retained_rules"]) == 3


def test_unknown_gap_scope_blocks_and_observed_false_scope_can_release():
    public, policy, binding = example(condition=Expr.ref("accredited"))
    gap = DocumentGap(
        gap_id="limit", evidence=policy.rules[0].evidence[0], reason="unrepresented limit"
    )
    blocked = policy.model_copy(update={"gaps": (gap,)})
    assert (
        decide_document(public, blocked, binding, observed(public, accredited=True))["answer"]
        == "abstain"
    )
    scoped = gap.model_copy(
        update={"applies_when": Expr.ref("suspended"), "scope_evidence": policy.rules[0].evidence}
    )
    scoped_policy = policy.model_copy(update={"gaps": (scoped,)})
    assert (
        decide_document(
            public, scoped_policy, binding, observed(public, accredited=True, suspended=False)
        )["answer"]
        == "yes"
    )


def test_question_cannot_change_actor_and_missing_target_is_explicit():
    public, policy, binding = example()
    bad_target = binding.goal.contract.targets[0].model_copy(update={"actor": "employer"})
    wrong = binding.model_copy(
        update={
            "goal": binding.goal.model_copy(
                update={
                    "contract": binding.goal.contract.model_copy(update={"targets": (bad_target,)})
                }
            )
        }
    )
    with pytest.raises(ValueError, match="actor/object"):
        validate_question(public, policy, wrong.model_dump(mode="json"), answer_mode="determinate")
    missing = QuestionProposal(
        status="missing_target",
        evidence=binding.evidence,
        reason="No source eligibility target",
        missing_target=TargetIdentity(
            symbol_id="new_eligibility",
            actor="applicant",
            action="qualify",
            object="entry",
            level="eligibility",
        ),
    )
    assert decide_document(public, policy, missing, Situation())["stop"] == "missing_target"


def test_requests_keep_phase_boundaries_and_bind_complete_source():
    public, policy, binding = example()
    source = source_request(public.policy_text)
    assert set(source["payload"]) == {"policy_text", "source_sha256"}
    assert source["payload"]["policy_text"] == public.policy_text
    q = question_request(public, policy, "conditional")
    assert q["payload"]["policy_sha256"] == fingerprint(policy)
    scenario = scenario_request(public, policy)
    assert set(scenario["payload"]) == {"scenario", "symbols"}
    assert all(s["kind"] == "fact" for s in scenario["payload"]["symbols"])


@pytest.mark.parametrize(
    "field,value,error",
    (
        ("source_sha256", "0" * 64, "different complete document"),
        ("rules", (), None),
    ),
)
def test_complete_source_binding(field, value, error):
    public, policy, _ = example()
    raw = policy.model_copy(update={field: value}).model_dump(mode="json")
    if error:
        with pytest.raises(ValueError, match=error):
            validate_policy(public.policy_text, raw)
    else:
        validate_policy(public.policy_text, raw)


def controller():
    path = Path(__file__).resolve().parents[1] / "bench/direct_measurement.py"
    spec = importlib.util.spec_from_file_location("direct_test_controller", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def return_pack(module, out, tmp_path, fill, *, mutate_request=False):
    count = len(list(tmp_path.glob("return-*.zip")))
    pending = tmp_path / f"pending-{count}.zip"
    returned = tmp_path / f"return-{count}.zip"
    module.export_pack(out, pending)
    with zipfile.ZipFile(pending) as source, zipfile.ZipFile(returned, "w") as target:
        for name in source.namelist():
            raw = source.read(name)
            if name.endswith("/response.json"):
                envelope = json.loads(raw)
                tid = name.split("/")[1]
                frame = module.read(out / "requests" / (tid + ".json"))
                envelope.update(
                    provider="synthetic fixture",
                    model="hand-authored control",
                    settings="deterministic",
                    response=fill(frame),
                )
                raw = json.dumps(envelope).encode()
            elif mutate_request and name.endswith("/request.json"):
                frame = json.loads(raw)
                frame["prompt"] += " changed"
                raw = json.dumps(frame).encode()
            target.writestr(name, raw)
    module.import_pack(out, returned)
    return returned


def begin(tmp_path, *, members=2):
    module = controller()
    public, policy, question = example()
    inputs = tmp_path / "public.json"
    module.write(
        inputs, [{"id": f"item_{i}", **public.model_dump(mode="json")} for i in range(members)]
    )
    out = tmp_path / "run"
    module.prepare(inputs, out, "determinate")
    return module, out, public, policy, question


def test_shared_offline_run_preserves_attempts_and_freezes_before_evaluation(tmp_path):
    module, out, public, policy, question = begin(tmp_path)
    assert module.status(out)["pending_phases"] == {"source": 1}
    with pytest.raises(ValueError, match="terminal"):
        module.freeze(out)
    for phase, response_value in (
        ("source", policy.model_dump(mode="json")),
        ("review", {"findings": [], "interpretation": "synthetic source review"}),
        ("question", question.model_dump(mode="json")),
        ("scenario", observed(public, accredited=True, suspended=False).model_dump(mode="json")),
    ):
        assert set(module.status(out)["pending_phases"]) == {phase}
        return_pack(module, out, tmp_path, lambda frame, value=response_value: value)
        module.advance(out)
    assert module.status(out)["states"] == {"COMMITTED": 2}
    assert module.freeze(out)["items"] == 2
    before = (out / "decision-freeze.json").read_bytes()
    module.advance(out)
    module.freeze(out)
    assert before == (out / "decision-freeze.json").read_bytes()
    assert len(list((out / "receipts").glob("*.json"))) == 6
    assert all(r["answer"] == "yes" for r in module.read(out / "decision-freeze.json")["items"])


def test_invalid_first_source_gets_one_explicit_repair_without_overwrite(tmp_path):
    module, out, public, policy, question = begin(tmp_path, members=1)
    return_pack(module, out, tmp_path, lambda frame: {})
    module.advance(out)
    assert module.status(out)["pending_phases"] == {"source_repair": 1}
    first = next((out / "receipts").glob("*.json"))
    frozen = first.read_bytes()
    return_pack(module, out, tmp_path, lambda frame: {})
    module.advance(out)
    assert module.status(out)["states"] == {"ERROR": 1}
    assert first.read_bytes() == frozen
    assert module.status(out)["rejected_tasks"] == 2
    assert not module.status(out)["pending_phases"]


def test_changed_returned_prompt_is_rejected_before_task_mutation(tmp_path):
    module, out, public, policy, question = begin(tmp_path, members=1)
    with pytest.raises(ValueError, match="changed"):
        return_pack(
            module, out, tmp_path, lambda frame: policy.model_dump(mode="json"), mutate_request=True
        )
    assert module.status(out)["pending_phases"] == {"source": 1}
    assert not (out / "receipts").exists()
    assert len(list((out / "returned").glob("*.zip"))) == 1


def test_missing_targets_are_repaired_as_one_document_batch_with_exact_reuse(tmp_path):
    module, out, public, policy, question = begin(tmp_path)
    missing = QuestionProposal(
        status="missing_target",
        evidence=question.evidence,
        reason="A required factual status is absent",
        missing_target=TargetIdentity(
            symbol_id="new_status",
            actor="applicant",
            action="hold a status",
            object="entry",
            level="fact",
        ),
    )
    for value in (
        policy.model_dump(mode="json"),
        {"findings": [], "interpretation": "source checked"},
        missing.model_dump(mode="json"),
    ):
        return_pack(module, out, tmp_path, lambda frame, value=value: value)
        module.advance(out)
    assert module.status(out)["pending_phases"] == {"source_repair": 1}
    state = module.read(out / "state.json")
    frame = module.read(
        out
        / "requests"
        / (next(k for k, v in state["tasks"].items() if v["phase"] == "source_repair") + ".json")
    )
    diagnostics = frame["payload"]["diagnostics"][0]
    assert len(diagnostics["questions"]) == 2
    assert "reason" not in diagnostics["questions"][0]
    assert diagnostics["questions"][0]["missing_target"]["symbol_id"] == "new_status"
    assert "scenario" not in frame["payload"]
    # An unchanged model cannot invent a newly supported target. Its identical
    # dependent review and question requests reuse the original negative reply.
    return_pack(module, out, tmp_path, lambda frame: policy.model_dump(mode="json"))
    module.advance(out)
    assert module.status(out)["states"] == {"ABSTAIN": 2}
    assert not module.status(out)["pending_phases"]
    assert any(t.get("reused_from") for t in module.read(out / "state.json")["tasks"].values())


def test_unique_exact_citation_alignment_is_logged_and_ambiguous_quote_fails():
    from app.translation.direct_service import align_citations

    value = {"evidence": [{"start": 99, "end": 100, "quote": "unique"}]}
    aligned, changes = align_citations(value, "a unique citation")
    assert value["evidence"][0]["start"] == 99
    assert aligned["evidence"][0]["start"] == 2
    assert changes[0]["original"] == [99, 100]
    with pytest.raises(ValueError, match="ambiguous"):
        align_citations(value, "unique unique")


def test_typed_prohibition_excludes_duty_without_duty_to_permission_bridge():
    public, policy, binding = example(condition=Expr.ref("accredited"))
    duty = DecisionSymbol(
        symbol_id="must_enter",
        kind="obligation",
        actor="applicant",
        object="entry",
        description="duty to enter",
    )
    target = TargetIdentity(
        symbol_id="must_enter",
        actor="applicant",
        action="enter",
        object="entry",
        level="obligation",
    )
    rule = policy.rules[0].model_copy(update={"rule_id": "duty", "head": Expr.ref("must_enter")})
    only_duty = policy.model_copy(
        update={
            "symbols": (*policy.symbols, duty),
            "targets": (*policy.targets, target),
            "rules": (rule,),
        }
    )
    # ID spelling is not a modal bridge. A duty does not prove permission.
    assert (
        decide_document(public, only_duty, binding, observed(public, accredited=True))["answer"]
        == "abstain"
    )
    ban = rule.model_copy(update={"rule_id": "ban", "head": Expr(op="not", arg=Expr.ref("entry"))})
    both = only_duty.model_copy(update={"rules": (rule, ban)})
    result = decide_document(public, both, binding, observed(public, accredited=True))
    assert result["answer"] == "abstain"
    assert result["verification"]["finding"] == "IMPOSSIBLE_PREMISES"
    assert result["generated_coherence_rule_ids"]


def test_scorer_refuses_missing_freeze_before_opening_annotations(tmp_path):
    path = Path(__file__).resolve().parents[1] / "bench/direct_score.py"
    spec = importlib.util.spec_from_file_location("direct_test_scorer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pytest.raises(FileNotFoundError, match="decision-freeze"):
        module.score(tmp_path, tmp_path / "sealed-annotations.json")


def test_scorer_keeps_errors_abstentions_and_conditionals_distinct():
    path = Path(__file__).resolve().parents[1] / "bench/direct_score.py"
    spec = importlib.util.spec_from_file_location("direct_test_scorer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = {
        str(i): {"answer": a, "status": s}
        for i, (a, s) in enumerate(
            (
                ("yes", "COMMITTED"),
                ("no", "COMMITTED"),
                ("abstain", "ABSTAIN"),
                ("conditional", "CONDITIONAL"),
                ("abstain", "ERROR"),
                ("yes", "COMMITTED"),
            )
        )
    }
    annotations = {str(i): {"answers": [["yes", []]], "not_answerable": False} for i in range(6)}
    annotations["5"]["answers"][0][1] = ["a condition"]
    scored, conditional = module.unconditional(rows, annotations)
    assert scored["counts"] == {"TP": 1, "FN": 1, "ABSTAIN": 1, "CONDITIONAL": 1, "ERROR": 1}
    assert scored["coverage"] == 2 / 5
    assert len(conditional) == 1


def test_all_unsupported_source_needs_no_invented_target():
    public, policy, binding = example()
    gap = DocumentGap(
        gap_id="unsupported",
        evidence=policy.rules[0].evidence[0],
        reason="Meaning outside the supported language",
    )
    unsupported = DocumentPolicy(
        source_sha256=source_hash(public.policy_text),
        gaps=(gap,),
        interpretation="Unsupported source meaning",
    )
    validate_policy(public.policy_text, unsupported.model_dump(mode="json"))
    assert not primitive_cards(unsupported)


def test_negative_factual_equivalence_and_dead_condition_diagnostics():
    from app.translation.direct_policy import source_fitness

    public, policy, binding = example(condition=Expr.ref("suspended"), mode="conditional")
    target = TargetIdentity(
        symbol_id="suspended",
        actor="applicant",
        action="is suspended",
        object="entry",
        level="fact",
    )
    definition = policy.rules[0].model_copy(
        update={
            "rule_id": "negative_definition",
            "relation": "equivalent",
            "condition": Expr.ref("accredited"),
            "head": Expr(op="not", arg=Expr.ref("suspended")),
        }
    )
    policy = policy.model_copy(
        update={"targets": (*policy.targets, target), "rules": (definition, *policy.rules)}
    )
    validate_policy(public.policy_text, policy.model_dump(mode="json"))
    result = decide_document(public, policy, binding, observed(public, accredited=False))
    assert result["answer"] == "yes"
    result = decide_document(public, policy, binding, Situation())
    assert result["answer"] == "conditional"
    dead = policy.rules[-1].model_copy(
        update={
            "condition": Expr(
                op="and", args=(Expr.ref("accredited"), Expr(op="not", arg=Expr.ref("accredited")))
            )
        }
    )
    policy = policy.model_copy(update={"rules": (definition, dead)})
    diagnostics = source_fitness(public.policy_text, policy)
    assert diagnostics["full_source_consistency"] == "sat"
    assert diagnostics["conditions_needing_review"][0]["rule_id"] == "entry_rule"


def test_ambiguous_json_is_rejected_before_intake():
    module = controller()
    with pytest.raises(ValueError, match="duplicate JSON"):
        module.parse_json('{"response": null, "response": {}}')
    with pytest.raises(ValueError, match="numeric constant"):
        module.parse_json('{"value": NaN}')
