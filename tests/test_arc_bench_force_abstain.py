"""Unit tests for the Sep11/Sep12 merge gates in arc_bench.py.

Does not import the full runner (that pulls PolicyProof DSL). Extracts the
pure functions by AST and checks source-level merge invariants.

Run:
    python test_arc_bench_force_abstain.py
    python -m unittest test_arc_bench_force_abstain -v
"""
from __future__ import annotations

from _arc_source import arc_bench_source, arc_bench_tree
import ast
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ARC_CANDIDATES = [
    _HERE / "arc_bench.py",
    _HERE.parent / "bench" / "arc_bench.py",
    Path("/workspace/artifacts/arc_bench.py"),
    Path("/workspace/attachments/arc_bench.py"),
    Path("/home/workdir/artifacts/policyproof-main/bench/arc_bench.py"),
]


def _arc_bench_path() -> Path:
    for p in _ARC_CANDIDATES:
        if p.is_file():
            return p
    raise FileNotFoundError(
        "arc_bench.py not found next to this test, in ../bench/, or in artifacts/"
    )


def _load_fns(*names: str) -> dict[str, object]:
    path = _arc_bench_path()
    tree = arc_bench_tree(path)
    wanted = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    missing = set(names) - {n.name for n in wanted}
    if missing:
        raise AssertionError(f"{path} missing functions: {sorted(missing)}")
    module = ast.Module(body=wanted, type_ignores=[])
    ast.fix_missing_locations(module)
    ns: dict[str, object] = {}
    exec(compile(module, str(path), "exec"), ns)
    return ns


def _source() -> str:
    return arc_bench_source(_arc_bench_path())


_COMMIT = dict(
    finding_already_conclusive=True,
    formalization_uncertain=False,
    scenario_unsupported=False,
    question_unsupported=False,
    sink_load_bearing=False,
    audit_ok=True,
    question_matched=True,
    is_bool_true=False,
    has_ambiguity=False,
    primary_polarity_abstain=False,
    narrow_permission_abstain=False,
)


class TestComputeForceAbstain(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ns = _load_fns("_compute_force_abstain")
        # Don't assign a function to a unittest class attr — it gets bound as a method.
        cls._force = ns["_compute_force_abstain"]  # type: ignore[assignment]

    def _call(self, **overrides):
        return type(self)._force(**{**_COMMIT, **overrides})

    def test_clean_conclusive_finding_commits(self):
        force, reasons = self._call()
        self.assertFalse(force)
        self.assertEqual(reasons, [])

    def test_leftover_scenario_uf_does_not_veto_valid_invalid(self):
        # Unmapped scenario leftovers are omissions, not asserted contradictions.
        # A conclusive VALID/INVALID finding therefore remains usable unless a
        # separate question/structural/audit gate blocks it.
        force, reasons = self._call(scenario_unsupported=True)
        self.assertFalse(force)
        self.assertEqual(reasons, [])


    def test_ambiguity_does_not_veto_valid_invalid(self):
        force, reasons = self._call(has_ambiguity=True)
        self.assertTrue(force)
        self.assertTrue(reasons)


    def test_uf_and_ambiguity_do_veto_when_finding_is_not_conclusive(self):
        force, reasons = self._call(
            finding_already_conclusive=False,
            scenario_unsupported=True,
            question_unsupported=True,
            has_ambiguity=True,
        )
        self.assertTrue(force)
        self.assertIn("unsupported scenario fragment", reasons)
        self.assertIn("unsupported question fragment", reasons)

    def test_question_unsupported_is_not_double_counted(self):
        # Earlier bug: question_unsupported in strict_translation_abstain AND
        # again unscoped in force_abstain, defeating the conclusive carve-out.
        force, reasons = self._call(question_unsupported=True)
        self.assertTrue(force)
        self.assertTrue(reasons)


    def test_phase1_errors_still_veto_conclusive_findings(self):
        # Module-level formalization errors remain load-bearing even when the
        # provisional solver finding is conclusive.
        force, reasons = self._call(formalization_uncertain=True)
        self.assertTrue(force)
        self.assertEqual(reasons, ["formalization diagnostics"])

    def test_policy_unsupported_is_diagnostic_unless_query_relevant(self):
        force, reasons = self._call(policy_unsupported=True)
        self.assertFalse(force)
        self.assertEqual(reasons, [])
        force, reasons = self._call(
            policy_unsupported=True, policy_unsupported_query_overlap=True
        )
        self.assertTrue(force)
        self.assertEqual(reasons, ["unsupported policy fragment overlaps queried action"])

    def test_sink_load_bearing_vetoes_conclusive(self):
        force, _ = self._call(sink_load_bearing=True)
        self.assertTrue(force)

    def test_unmatched_or_bool_true_vetoes(self):
        force, _ = self._call(question_matched=False)
        self.assertTrue(force)
        force, _ = self._call(is_bool_true=True)
        self.assertFalse(force)


    def test_polarity_and_narrow_permission_veto(self):
        force, _ = self._call(primary_polarity_abstain=True)
        self.assertFalse(force)
        force, _ = self._call(narrow_permission_abstain=True)
        self.assertFalse(force)


    def test_failed_det_audit_vetoes(self):
        force, _ = self._call(audit_ok=False)
        self.assertTrue(force)


class TestNarrowPermission(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ns = _load_fns("_should_abstain_invalid_narrow_permission")
        cls._narrow = ns["_should_abstain_invalid_narrow_permission"]  # type: ignore[assignment]

    def test_directly_vs_broader_sibling(self):
        self.assertTrue(
            type(self)._narrow(
                ["may_apply_directly"], ["may_apply_directly", "may_apply_to_court"]
            )
        )

    def test_no_sibling_does_not_fire(self):
        self.assertFalse(
            type(self)._narrow(["may_apply_directly"], ["may_apply_directly"])
        )

    def test_multi_symbol_conclusion_does_not_fire(self):
        self.assertFalse(
            type(self)._narrow(
                ["may_apply_directly", "may_apply_to_court"],
                ["may_apply_directly", "may_apply_to_court"],
            )
        )

    def test_non_directly_permission_does_not_fire(self):
        self.assertFalse(
            type(self)._narrow(
                ["may_apply_to_court"], ["may_apply_to_court", "may_apply"]
            )
        )


class TestMergeSourceInvariants(unittest.TestCase):
    """Guardrails so the merge does not regress to Sep10/Sep12 fail-closed gates."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.src = _source()

    def test_formalization_uncertain_is_errors_only(self):
        self.assertIn("formalization_uncertain = bool(errors)", self.src)
        self.assertIn("policy_unsupported_fragments = tuple", self.src)
        self.assertIn("policy_unsupported=bool(policy_unsupported_fragments)", self.src)
        self.assertNotIn("formalization_uncertain = bool(errors or warnings)", self.src)

    def test_llm_semantic_audit_is_advisory(self):
        force = _load_fns("_compute_force_abstain")["_compute_force_abstain"]
        for conclusive in (True, False):
            answer, reasons = force(**{**_COMMIT, "finding_already_conclusive": conclusive, "question_unsupported": True})
            self.assertTrue(answer)
            self.assertIn("unsupported question fragment", reasons)

    def test_question_prompt_is_meaning_match_not_explicit_rule_text(self):
        self.assertIn("Match meaning, actor, governed action/status, and speech act", self.src)
        self.assertNotIn("If mapping is not explicit in supplied rules", self.src)

    def test_initial_question_prompt_has_no_worked_examples(self):
        self.assertIn("source-backed rule outputs", self.src)
        self.assertNotIn("may_claim_activity_subsidy", self.src)

    def test_force_abstain_scopes_ambiguity_to_non_conclusive(self):
        force = _load_fns("_compute_force_abstain")["_compute_force_abstain"]
        for conclusive in (True, False):
            answer, reasons = force(**{**_COMMIT, "finding_already_conclusive": conclusive, "question_unsupported": True})
            self.assertTrue(answer)
            self.assertIn("unsupported question fragment", reasons)



# ── Gate instrumentation / ablation (flag-gated; defaults == prior behavior) ──

import itertools  # noqa: E402

_GATE_FLAGS = (
    "formalization_uncertain", "policy_unsupported_query_overlap", "scenario_unsupported",
    "scenario_structural_issue", "question_unsupported", "question_structural_issue",
    "fragmentation_abstain", "has_ambiguity",
)
_LEGACY_ORDER = (
    "formalization diagnostics",
    "unsupported policy fragment overlaps queried action",
    "unsupported scenario fragment",
    "scenario structural validation issue",
    "unsupported question fragment",
    "question structural validation issue",
    "load-bearing fragmented-sufficiency ambiguity",
    "ambiguous translation",
)


class TestGateInstrumentation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ns = _load_fns("_compute_force_abstain")
        cls._force = ns["_compute_force_abstain"]  # type: ignore[assignment]

    def _call(self, **overrides):
        return type(self)._force(**{**_COMMIT, **overrides})

    def test_default_reasons_match_pre_instrumentation_logic_for_every_combination(self):
        # Reference = the historical inline logic, reproduced verbatim.
        def reference(**kw):
            reasons = []
            if kw["formalization_uncertain"]:
                reasons.append(_LEGACY_ORDER[0])
            if kw["policy_unsupported_query_overlap"]:
                reasons.append(_LEGACY_ORDER[1])
            if kw["scenario_unsupported"] and not kw["finding_already_conclusive"]:
                reasons.append(_LEGACY_ORDER[2])
            if kw["scenario_structural_issue"]:
                reasons.append(_LEGACY_ORDER[3])
            if kw["question_unsupported"]:
                reasons.append(_LEGACY_ORDER[4])
            if kw["question_structural_issue"]:
                reasons.append(_LEGACY_ORDER[5])
            if kw["fragmentation_abstain"]:
                reasons.append(_LEGACY_ORDER[6])
            if kw["has_ambiguity"]:
                reasons.append(_LEGACY_ORDER[7])
            return (bool(reasons) or kw["sink_load_bearing"] or not kw["audit_ok"]
                    or not kw["question_matched"]), reasons

        for conclusive in (True, False):
            for bits in itertools.product((False, True), repeat=len(_GATE_FLAGS)):
                kw = {**_COMMIT, "finding_already_conclusive": conclusive,
                      **dict(zip(_GATE_FLAGS, bits))}
                self.assertEqual(type(self)._force(**kw), reference(**kw), msg=str(kw))

    def test_fired_out_lists_gates_in_legacy_reason_order(self):
        fired: list[str] = []
        _, reasons = self._call(
            finding_already_conclusive=False,
            **{name: True for name in _GATE_FLAGS},
            fired_out=fired,
        )
        self.assertEqual(
            fired,
            ["formalization", "policy_overlap", "scenario_unsupported", "scenario_structural",
             "question_unsupported", "question_structural", "fragmentation", "ambiguity"],
        )
        self.assertEqual(tuple(reasons), _LEGACY_ORDER)

    def test_fired_out_excludes_conclusive_scenario_leftovers(self):
        fired: list[str] = []
        self._call(scenario_unsupported=True, fired_out=fired)
        self.assertEqual(fired, [])

    def test_ablate_removes_only_that_reason(self):
        fired: list[str] = []
        force, reasons = self._call(
            question_unsupported=True, policy_unsupported_query_overlap=True,
            ablate=frozenset({"question_unsupported"}), fired_out=fired,
        )
        self.assertTrue(force)
        self.assertEqual(reasons, ["unsupported policy fragment overlaps queried action"])
        self.assertIn("question_unsupported", fired)  # fired_out is pre-ablation

    def test_ablating_the_sole_blocker_commits(self):
        for flag, gate in (
            ("policy_unsupported_query_overlap", "policy_overlap"),
            ("scenario_structural_issue", "scenario_structural"),
            ("question_unsupported", "question_unsupported"),
            ("question_structural_issue", "question_structural"),
            ("fragmentation_abstain", "fragmentation"),
            ("has_ambiguity", "ambiguity"),
        ):
            force, _ = self._call(**{flag: True})
            self.assertTrue(force, flag)
            force, reasons = self._call(**{flag: True}, ablate=frozenset({gate}))
            self.assertFalse(force, flag)
            self.assertEqual(reasons, [])

    def test_hard_gates_are_not_ablatable(self):
        everything = frozenset({
            "formalization", "sink_load_bearing", "audit", "question_matched",
            "policy_overlap", "scenario_structural", "question_unsupported",
            "question_structural", "fragmentation", "ambiguity",
        })
        self.assertTrue(self._call(sink_load_bearing=True, ablate=everything)[0])
        self.assertTrue(self._call(audit_ok=False, ablate=everything)[0])
        self.assertTrue(self._call(question_matched=False, ablate=everything)[0])
        force, reasons = self._call(formalization_uncertain=True, ablate=everything)
        self.assertTrue(force)
        self.assertEqual(reasons, ["formalization diagnostics"])

    def test_legacy_answer_gates_default_off_and_probe_when_on(self):
        probes = dict(is_bool_true=True, primary_polarity_abstain=True, narrow_permission_abstain=True)
        self.assertEqual(self._call(**probes), (False, []))
        for key in probes:
            force, reasons = self._call(**{key: True}, legacy_answer_gates=True)
            self.assertTrue(force, key)
            self.assertEqual(len(reasons), 1)
            self.assertTrue(reasons[0].startswith("legacy gate:"))
        self.assertEqual(self._call(legacy_answer_gates=True), (False, []))

    def test_ablatable_set_matches_module_constant(self):
        tree = ast.parse(_source())
        consts = [
            n for n in tree.body
            if isinstance(n, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "ABLATABLE_GATES" for t in n.targets)
        ]
        self.assertEqual(len(consts), 1)
        declared = set(ast.literal_eval(consts[0].value.args[0]))  # frozenset({...})
        every = {"policy_overlap", "scenario_structural", "question_unsupported",
                 "question_structural", "fragmentation", "ambiguity"}
        self.assertEqual(declared, every)
        flag_for = {
            "policy_overlap": "policy_unsupported_query_overlap",
            "scenario_structural": "scenario_structural_issue",
            "question_unsupported": "question_unsupported",
            "question_structural": "question_structural_issue",
            "fragmentation": "fragmentation_abstain",
            "ambiguity": "has_ambiguity",
        }
        for gate in declared:  # the inline copy inside the function agrees
            force, _ = self._call(**{flag_for[gate]: True}, ablate=frozenset({gate}))
            self.assertFalse(force, gate)


if __name__ == "__main__":  # re-run guard for direct execution after the additions
    unittest.main()
