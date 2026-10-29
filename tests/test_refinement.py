import importlib.util
import json
import sys
from pathlib import Path

import pytest
from app.dsl.ast import Expr
from app.translation.decision import (
    Citation,
    DecisionIssue,
    DecisionSymbol,
    InputCitation,
    Observation,
    SourceRule,
)
from app.translation.direct_policy import (
    DocumentGap,
    QuestionProposal,
    decide_document,
    source_hash,
)
from app.translation.direct_service import SourceReview, align_citations
from app.translation.refinement import (
    GapDisposition,
    Resolution,
    SourceRevision,
    make_agenda,
    validate_revision,
)
from app.translation.route_models import DecisionContract, QuestionTarget, RouteGoal, TargetIdentity
from test_direct_policy import begin as legacy_begin
from test_direct_policy import example, observed, return_pack


def controller():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "bench"))
    spec = importlib.util.spec_from_file_location(
        "refinement_test_controller", root / "bench/refinement_measurement.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def begin(tmp_path, *, members=1):
    module = controller()
    public, policy, binding = example(mode="conditional")
    inputs, out = tmp_path / "public.json", tmp_path / "run"
    module.write(
        inputs,
        [
            {
                "id": f"item_{i}",
                **public.model_copy(update={"question": public.question + " " * i}).model_dump(
                    mode="json"
                ),
            }
            for i in range(members)
        ],
    )
    module.prepare(inputs, out, "conditional")
    return module, out, public, policy, binding


def missing(frame, policy):
    text = frame["payload"]["question"]
    return QuestionProposal(
        status="missing_target",
        evidence=(Citation(start=0, end=len(text), quote=text),),
        reason="SCENARIO_ONLY_REASON must not enter a source agenda",
        missing_target=TargetIdentity(
            symbol_id="requested_status",
            actor="applicant",
            action="hold a status",
            object="entry",
            level="fact",
        ),
    ).model_dump(mode="json")


def finding(policy):
    return {
        "findings": [
            {
                "kind": "scope",
                "rule_ids": [policy.rules[0].rule_id],
                "evidence": [policy.rules[0].evidence[0].model_dump()],
                "correction": "Check the full source scope",
            }
        ],
        "interpretation": "Synthetic independent review",
    }


def revision(policy, frame):
    agenda = frame["payload"]["agenda"]
    ids = [x["agenda_id"] for k in ("findings", "target_demands") for x in agenda[k]]
    return SourceRevision(
        policy=policy,
        resolutions=tuple(
            Resolution(
                agenda_id=k,
                disposition="retained",
                evidence=policy.rules[0].evidence,
                reason="Source supports the current interpretation",
            )
            for k in ids
        ),
        gap_dispositions=tuple(
            GapDisposition(
                gap_id=g.gap_id,
                disposition="retained_unknown",
                replacement_gap_ids=(g.gap_id,),
                evidence=(g.evidence,),
                reason="Scope remains unknown",
            )
            for g in policy.gaps
        ),
        interpretation="Complete synthetic revision; no answer is supplied",
    ).model_dump(mode="json")


def enter_collection(module, out, tmp_path, policy):
    return_pack(module, out, tmp_path, lambda _: policy.model_dump(mode="json"))
    module.advance(out)


def enter_revision(module, out, tmp_path, policy):
    enter_collection(module, out, tmp_path, policy)
    return_pack(
        module,
        out,
        tmp_path,
        lambda f: finding(policy) if f["phase"] == "review" else missing(f, policy),
    )
    module.advance(out)
    assert module.status(out)["pending_phases"] == {"source_revision": 1}


@pytest.mark.parametrize("source", ["scenario", "policy_text"])
def test_single_phase_typed_diagnostic_citation(source):
    raw = {"evidence": [{"source": source, "start": 0, "end": 4, "quote": "text"}]}
    aligned, changes = align_citations(raw, "text", default_source=source)
    assert aligned == raw and not changes
    other = "question" if source == "scenario" else "scenario"
    with pytest.raises(ValueError, match="unavailable"):
        align_citations(raw, "text", default_source=other)


def test_phase_alignment_retains_raw_and_logs_unique_offset_correction():
    raw = {"evidence": [{"source": "scenario", "start": 8, "end": 12, "quote": "text"}]}
    aligned, changes = align_citations(raw, "a text", default_source="scenario")
    assert raw["evidence"][0]["start"] == 8
    assert aligned["evidence"][0]["start"] == 2
    assert changes[0]["original"] == [8, 12]


def test_review_and_all_questions_precede_the_single_semantic_agenda(tmp_path):
    module, out, public, policy, _ = begin(tmp_path, members=2)
    enter_collection(module, out, tmp_path, policy)
    assert module.status(out)["pending_phases"] == {"review": 1, "question": 2}
    return_pack(
        module, out, tmp_path, lambda f: finding(policy) if f["phase"] == "review" else None
    )
    module.advance(out)
    assert module.status(out)["semantic_agendas_issued"] == 0
    return_pack(
        module,
        out,
        tmp_path,
        lambda f: missing(f, policy) if f["payload"]["question"] == public.question else None,
    )
    module.advance(out)
    assert module.status(out)["semantic_agendas_issued"] == 0
    return_pack(module, out, tmp_path, lambda f: missing(f, policy))
    module.advance(out)
    state = module.read(out / "state.json")
    pending = [(k, t) for k, t in state["tasks"].items() if t["status"] == "PENDING"]
    assert len(pending) == 1 and pending[0][1]["phase"] == "source_revision"
    frame = module.read(out / "requests" / (pending[0][0] + ".json"))
    agenda = frame["payload"]["agenda"]
    assert len(agenda["findings"]) == 1 and len(agenda["target_demands"]) == 2
    assert "reference_context" not in json.dumps(frame["payload"])
    assert "SCENARIO_ONLY_REASON" not in json.dumps(frame["payload"])


def test_structural_source_correction_does_not_spend_semantic_agenda(tmp_path):
    module, out, _, policy, _ = begin(tmp_path)
    return_pack(module, out, tmp_path, lambda _: {})
    module.advance(out)
    assert module.status(out)["pending_phases"] == {"source_repair": 1}
    assert module.status(out)["semantic_agendas_issued"] == 0
    return_pack(module, out, tmp_path, lambda _: policy.model_dump(mode="json"))
    module.advance(out)
    return_pack(
        module,
        out,
        tmp_path,
        lambda f: finding(policy) if f["phase"] == "review" else missing(f, policy),
    )
    module.advance(out)
    assert module.status(out)["semantic_agendas_issued"] == 1
    assert module.status(out)["structural_source_corrections_issued"] == 1
    assert module.status(out)["pending_phases"] == {"source_revision": 1}


def gap_example():
    public, policy, binding = example()
    gap = DocumentGap(
        gap_id="uncertain",
        evidence=policy.rules[0].evidence[0],
        reason="Possible additional limitation",
    )
    policy = policy.model_copy(update={"gaps": (gap,)})
    agenda = make_agenda(policy, SourceReview(findings=(), interpretation="No finding"), [])
    response = SourceRevision(
        policy=policy,
        resolutions=(),
        gap_dispositions=(
            GapDisposition(
                gap_id=gap.gap_id,
                disposition="retained_unknown",
                replacement_gap_ids=(gap.gap_id,),
                evidence=(gap.evidence,),
                reason="Uncertainty retained",
            ),
        ),
        interpretation="Retain source uncertainty",
    )
    return public, policy, binding, agenda, response


def test_retained_unknown_gap_remains_a_real_runtime_blocker():
    public, policy, binding, agenda, response = gap_example()
    value = validate_revision(public.policy_text, policy, agenda, response.model_dump(mode="json"))
    result = decide_document(
        public, value.policy, binding, observed(public, accredited=True, suspended=False)
    )
    assert result["answer"] == "abstain"
    assert result["gap_dispositions"][0]["blocking"]


@pytest.mark.parametrize(
    "change", ["omit", "duplicate", "silent_drop", "false_scope", "absent_rule", "wrong_quote"]
)
def test_gap_ledger_cannot_silently_skip_or_relabel_previous_gaps(change):
    public, policy, _, agenda, response = gap_example()
    raw = response.model_dump(mode="json")
    if change == "omit":
        raw["gap_dispositions"] = []
    if change == "duplicate":
        raw["gap_dispositions"] *= 2
    if change == "silent_drop":
        raw["policy"]["gaps"] = []
    if change == "false_scope":
        raw["gap_dispositions"][0]["disposition"] = "scoped"
    if change == "absent_rule":
        raw["policy"]["gaps"] = []
        raw["gap_dispositions"][0].update(
            disposition="represented", replacement_gap_ids=[], rule_ids=["not_a_rule"]
        )
    if change == "wrong_quote":
        raw["gap_dispositions"][0]["evidence"][0]["quote"] = "invented"
    with pytest.raises(ValueError):
        validate_revision(public.policy_text, policy, agenda, raw)


@pytest.mark.parametrize("disposition", ["scoped", "represented", "unrelated"])
def test_gap_dispositions_require_corresponding_model_objects(disposition):
    public, policy, _, agenda, response = gap_example()
    raw = response.model_dump(mode="json")
    item = raw["gap_dispositions"][0]
    item["disposition"] = disposition
    if disposition == "scoped":
        raw["policy"]["gaps"][0].update(
            affected_targets=["entry"], scope_evidence=[policy.gaps[0].evidence.model_dump()]
        )
    else:
        raw["policy"]["gaps"] = []
        item["replacement_gap_ids"] = []
        if disposition == "represented":
            item["rule_ids"] = [policy.rules[0].rule_id]
    validate_revision(public.policy_text, policy, agenda, raw)


def test_every_finding_and_demand_needs_an_explicit_resolution():
    public, policy, _ = example()
    review = SourceReview.model_validate(finding(policy))
    agenda = make_agenda(policy, review, [])
    response = SourceRevision(
        policy=policy, resolutions=(), gap_dispositions=(), interpretation="Ignored review finding"
    )
    with pytest.raises(ValueError, match="agenda_id"):
        validate_revision(public.policy_text, policy, agenda, response.model_dump(mode="json"))


def test_post_repair_review_precedes_rebinding_and_changed_policy_invalidates_old_binding(tmp_path):
    module, out, _, policy, _ = begin(tmp_path)
    enter_revision(module, out, tmp_path, policy)
    changed = policy.model_copy(
        update={"interpretation": policy.interpretation + " Complete repair audit."}
    )
    return_pack(module, out, tmp_path, lambda f: revision(changed, f))
    module.advance(out)
    assert module.status(out)["pending_phases"] == {"review": 1}
    return_pack(
        module, out, tmp_path, lambda _: {"findings": [], "interpretation": "Repair accepted"}
    )
    module.advance(out)
    assert module.status(out)["pending_phases"] == {"question": 1}
    state = module.read(out / "state.json")
    tid = next(k for k, t in state["tasks"].items() if t["status"] == "PENDING")
    assert "-g1-question-" in tid
    assert state["tasks"][tid].get("reused_from") is None


def test_remaining_review_defect_stops_without_another_semantic_round(tmp_path):
    module, out, _, policy, _ = begin(tmp_path)
    enter_revision(module, out, tmp_path, policy)
    return_pack(module, out, tmp_path, lambda f: revision(policy, f))
    module.advance(out)
    return_pack(module, out, tmp_path, lambda _: finding(policy))
    module.advance(out)
    assert module.status(out)["states"] == {"ABSTAIN": 1}
    assert module.status(out)["semantic_agendas_issued"] == 1
    assert not module.status(out)["pending_phases"]


def test_invalid_revision_gets_only_one_structural_correction_and_retains_first_reply(tmp_path):
    module, out, _, policy, _ = begin(tmp_path)
    enter_revision(module, out, tmp_path, policy)
    return_pack(module, out, tmp_path, lambda _: {})
    receipts = {p: p.read_bytes() for p in (out / "receipts").glob("*.json")}
    module.advance(out)
    assert module.status(out)["pending_phases"] == {"source_revision_repair": 1}
    return_pack(module, out, tmp_path, lambda _: {})
    module.advance(out)
    assert module.status(out)["states"] == {"ERROR": 1}
    assert module.status(out)["semantic_agendas_issued"] == 1
    assert all(p.read_bytes() == raw for p, raw in receipts.items())


def test_scenario_diagnostic_input_citation_passes_end_to_end(tmp_path):
    module, out, public, policy, binding = begin(tmp_path)
    enter_collection(module, out, tmp_path, policy)
    return_pack(
        module,
        out,
        tmp_path,
        lambda f: (
            {"findings": [], "interpretation": "Source checked"}
            if f["phase"] == "review"
            else binding.model_dump(mode="json")
        ),
    )
    module.advance(out)
    diagnostic = DecisionIssue(
        issue_id="suspension_unknown",
        owner="scenario",
        kind="missing_fact",
        symbols=("suspended",),
        reason="No suspension statement is used by this control",
        evidence=(
            InputCitation(
                start=0, end=len(public.scenario), quote=public.scenario, source="scenario"
            ),
        ),
    )
    situation = observed(public, accredited=True).model_copy(update={"diagnostics": (diagnostic,)})
    return_pack(module, out, tmp_path, lambda _: situation.model_dump(mode="json"))
    module.advance(out)
    assert module.status(out)["states"] == {"CONDITIONAL": 1}
    assert module.freeze(out)["items"] == 1


def test_invalid_review_cancels_unreturned_questions_without_orphan_tasks(tmp_path):
    module, out, _, policy, _ = begin(tmp_path)
    enter_collection(module, out, tmp_path, policy)
    return_pack(module, out, tmp_path, lambda f: {} if f["phase"] == "review" else None)
    module.advance(out)
    assert module.status(out)["states"] == {"ERROR": 1}
    assert not module.status(out)["pending_phases"]
    assert any(
        t["status"] == "CANCELLED" for t in module.read(out / "state.json")["tasks"].values()
    )


def completed_parent(tmp_path):
    module, out, public, policy, binding = legacy_begin(tmp_path, members=1)
    for value in (
        policy.model_dump(mode="json"),
        {"findings": [], "interpretation": "Checked"},
        binding.model_dump(mode="json"),
        observed(public, accredited=True, suspended=False).model_dump(mode="json"),
    ):
        return_pack(module, out, tmp_path, lambda _, v=value: v)
        module.advance(out)
    module.freeze(out)
    return out


def test_seed_reuses_only_exact_requests_and_keeps_frozen_parent_untouched(tmp_path):
    parent = completed_parent(tmp_path)
    before = {p: p.read_bytes() for p in parent.rglob("*") if p.is_file()}
    module = controller()
    out = tmp_path / "child"
    result = module.seed(parent, out)
    assert result["states"] == {"COMMITTED": 1}
    assert result["new_recorded_replies"] == 0
    assert result["reused_tasks"] == 3
    assert all(p.read_bytes() == raw for p, raw in before.items())
    assert module.freeze(out)["items"] == 1


@pytest.mark.parametrize("part", ["request", "receipt", "validated", "result"])
def test_seed_rejects_tampered_parent_before_creating_child(tmp_path, part):
    parent = completed_parent(tmp_path)
    state = json.loads((parent / "state.json").read_text())
    tid = next(t for t in state["tasks"] if state["tasks"][t]["phase"] == "source")
    paths = {
        "request": parent / "requests" / (tid + ".json"),
        "receipt": parent / state["tasks"][tid]["receipt"],
        "validated": parent / "validated" / (tid + ".json"),
        "result": parent / state["items"]["item_0"]["result"],
    }
    raw = json.loads(paths[part].read_text())
    raw["tampered"] = True
    paths[part].write_text(json.dumps(raw))
    module = controller()
    with pytest.raises(ValueError):
        module.seed(parent, tmp_path / "child")
    assert not (tmp_path / "child").exists()


def test_missing_source_meaning_is_repaired_then_rebound_and_proved(tmp_path):
    module = controller()
    public, partial, _ = example()
    additional = "Licensed applicants may train."
    text = public.policy_text + " " + additional
    public = public.model_copy(
        update={"policy_text": text, "question": "May I train?", "scenario": "I am licensed."}
    )
    partial = partial.model_copy(update={"source_sha256": source_hash(text)})
    qev = (Citation(start=0, end=len(public.question), quote=public.question),)
    target = TargetIdentity(
        symbol_id="train", actor="applicant", action="train", object="training", level="permission"
    )
    demand = QuestionProposal(
        status="missing_target",
        evidence=qev,
        reason="Training target absent",
        missing_target=target,
    )
    training = DecisionSymbol(
        symbol_id="train",
        kind="permission",
        description="Permission to train",
        actor="applicant",
        object="training",
    )
    licensed = DecisionSymbol(
        symbol_id="licensed",
        kind="fact",
        description="Applicant is licensed",
        actor="applicant",
        object="training",
    )
    evidence = (Citation(start=text.index(additional), end=len(text), quote=additional),)
    complete = partial.model_copy(
        update={
            "symbols": (*partial.symbols, licensed, training),
            "targets": (*partial.targets, target),
            "rules": (
                *partial.rules,
                SourceRule(
                    rule_id="training_rule",
                    relation="sufficient",
                    condition=Expr.ref("licensed"),
                    head=Expr.ref("train"),
                    evidence=evidence,
                    interpretation=additional,
                ),
            ),
        }
    )
    binding = QuestionProposal(
        status="supported",
        evidence=qev,
        reason="Exact source meaning",
        goal=RouteGoal(
            symbols=(training,),
            query=Expr.ref("train"),
            question_evidence=qev,
            interpretation=public.question,
            contract=DecisionContract(
                answer_mode="determinate",
                targets=(QuestionTarget(**target.model_dump(), evidence=qev),),
                interpretation=public.question,
            ),
        ),
    )
    review = {
        "findings": [
            {
                "kind": "missing_meaning",
                "rule_ids": [],
                "evidence": [evidence[0].model_dump()],
                "correction": "Represent licensed applicants' training permission",
            }
        ],
        "interpretation": "Missing independent source rule",
    }
    inputs, out = tmp_path / "public.json", tmp_path / "run"
    module.write(inputs, [{"id": "control", **public.model_dump(mode="json")}])
    module.prepare(inputs, out, "determinate")
    enter_collection(module, out, tmp_path, partial)
    return_pack(
        module,
        out,
        tmp_path,
        lambda f: review if f["phase"] == "review" else demand.model_dump(mode="json"),
    )
    module.advance(out)

    def fill_revision(frame):
        value = revision(complete, frame)
        for item in value["resolutions"]:
            item.update(
                disposition="changed",
                rule_ids=["training_rule"],
                target_ids=["train"],
                evidence=[evidence[0].model_dump()],
            )
        return value

    return_pack(module, out, tmp_path, fill_revision)
    module.advance(out)
    assert module.status(out)["pending_phases"] == {"review": 1}
    return_pack(
        module,
        out,
        tmp_path,
        lambda _: {"findings": [], "interpretation": "Complete source repair checked"},
    )
    module.advance(out)
    return_pack(module, out, tmp_path, lambda _: binding.model_dump(mode="json"))
    module.advance(out)
    situation = {
        "observations": [
            Observation(
                assertion=Expr.ref("licensed"),
                evidence=(Citation(start=0, end=len(public.scenario), quote=public.scenario),),
                interpretation="Explicit licence fact",
            ).model_dump(mode="json")
        ],
        "issues": [],
        "diagnostics": [],
    }
    return_pack(module, out, tmp_path, lambda _: situation)
    module.advance(out)
    assert module.freeze(out)["items"] == 1
    result = module.read(out / "decision-freeze.json")["items"][0]
    assert result["answer"] == "yes"
    assert result["retained_rules"] == ["entry_rule", "training_rule"]
    assert module.status(out)["semantic_agendas_issued"] == 1
    # A revised source has a distinct policy file and receipt. Preserve that
    # origin across multiple child experiments without task/result collisions.
    child = tmp_path / "child_of_revised_source"
    seeded = module.seed(out, child)
    assert seeded["pending_phases"] == {"review": 1}
    return_pack(
        module,
        child,
        tmp_path,
        lambda _: {"findings": [], "interpretation": "Source checked independently"},
    )
    module.advance(child)
    assert module.status(child)["states"] == {"COMMITTED": 1}
    module.freeze(child)
    grandchild = tmp_path / "grandchild_of_revised_source"
    assert module.seed(child, grandchild)["states"] == {"COMMITTED": 1}
    assert (
        module.read(child / "state.json")["task_namespace"]
        != module.read(grandchild / "state.json")["task_namespace"]
    )


def test_question_structural_budget_is_not_reset_after_source_generation(tmp_path):
    module, out, _, policy, _ = begin(tmp_path)
    enter_collection(module, out, tmp_path, policy)
    return_pack(
        module,
        out,
        tmp_path,
        lambda f: {"findings": [], "interpretation": "Checked"} if f["phase"] == "review" else {},
    )
    module.advance(out)
    assert module.status(out)["pending_phases"] == {"question_repair": 1}
    return_pack(module, out, tmp_path, lambda f: missing(f, policy))
    module.advance(out)
    changed = policy.model_copy(update={"interpretation": "New audited policy generation"})
    return_pack(module, out, tmp_path, lambda f: revision(changed, f))
    module.advance(out)
    return_pack(module, out, tmp_path, lambda _: {"findings": [], "interpretation": "Accepted"})
    module.advance(out)
    return_pack(module, out, tmp_path, lambda _: {})
    module.advance(out)
    assert module.status(out)["states"] == {"ERROR": 1}
    assert not module.status(out)["pending_phases"]


def test_changed_complete_request_cannot_reuse_a_recorded_reply(tmp_path):
    from app.translation.decision import fingerprint

    parent = completed_parent(tmp_path)
    module = controller()
    state = module.read(parent / "state.json")
    for task in state["tasks"].values():
        task["lineage_only"] = True
    old = next(k for k, t in state["tasks"].items() if t["phase"] == "question")
    frame = module.read(parent / "requests" / (old + ".json"))
    frame["prompt"] += "\nA different complete request."
    frame["request_sha256"] = fingerprint({k: v for k, v in frame.items() if k != "request_sha256"})
    doc_id = next(iter(state["documents"]))
    task = module.ensure(parent, state, doc_id, "new_request", frame)
    assert task["status"] == "PENDING" and "receipt" not in task
