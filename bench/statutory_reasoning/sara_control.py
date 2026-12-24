"""Qualify two manually interpreted SARA 3.1 statute fragments on training cases."""

from __future__ import annotations

import argparse
import io
import json
import platform
import tarfile
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from app.dsl.ast import (
    BOOL,
    INT,
    Claim,
    Declaration,
    EnumDecl,
    Expr,
    ExprOp,
    PolicyModule,
    Rule,
    Sort,
    SortKind,
    SourceRef,
    SymbolDecl,
)
from app.verifier.batch import verify_many
from app.verifier.models import Finding

RELEASE_SHA256 = "1dc7076b9133c5f3c35e5be5a99da4bc2db0e7624231538417c177f7ae5d981b"
RELEASE_URL = "https://nlp.jhu.edu/law/sara_v3/sara_v3.1.tar.gz"
RELEASE_ROOT = "sara_v3.1"
PERSON = Sort(kind=SortKind.ENUM, enum_id="person")
TIMEOUT_MS = 2_000
AMOUNT_A_USD = 300_000
AMOUNT_D_USD = AMOUNT_A_USD // 2
HEAD_OF_HOUSEHOLD_BASE_USD = 4_400


def conjunction(*args: Expr) -> Expr:
    return Expr(op=ExprOp.AND, args=args)


def disjunction(*args: Expr) -> Expr:
    return Expr(op=ExprOp.OR, args=args)


def negate(arg: Expr) -> Expr:
    return Expr(op=ExprOp.NOT, arg=arg)


def equal(left: Expr, right: Expr) -> Expr:
    return Expr(op=ExprOp.EQ, left=left, right=right)


def implies(antecedent: Expr, consequent: Expr) -> Expr:
    return Expr(op=ExprOp.IMPLIES, antecedent=antecedent, consequent=consequent)


def dollars(name: str, amount: int) -> Expr:
    return equal(Expr.ref(name), Expr.integer(amount))


def span(sources: dict[str, str], section: str, marker: str) -> SourceRef:
    text = sources[section]
    start = text.index(marker)
    stop = text.find("\n", start)
    return SourceRef(span_id=section, start=start, end=len(text) if stop == -1 else stop)


def declarations(spec: dict[str, tuple[Sort, str]]) -> tuple[Declaration, ...]:
    return (
        EnumDecl(
            enum_id="person", name="People in the training fixtures", members=("alice", "bob")
        ),
        *(
            SymbolDecl(symbol_id=key, name=key, sort=sort, description=meaning)
            for key, (sort, meaning) in spec.items()
        ),
    )


def policies(sources: dict[str, str]) -> dict[str, PolicyModule]:
    common = {
        "taxpayer": (PERSON, "Person to whom the query applies"),
        "tax_year": (INT, "Calendar year in which the taxable year starts"),
        "married": (BOOL, "Married for the relevant tax year under section 7703"),
        "joint_return": (BOOL, "Filed a joint return for the year"),
        "separate_return": (BOOL, "Filed a separate return for the year"),
    }
    filing_modes = Rule(
        rule_id="exclusive_filing_modes",
        name="One return classification per taxpayer and year in this scope",
        assertion=negate(conjunction(Expr.ref("joint_return"), Expr.ref("separate_return"))),
    )
    policy63 = PolicyModule(
        module_id="sara_section63",
        source_document_ids=("section2", "section63", "section7703"),
        declarations=declarations(
            common
            | {
                "spouse": (PERSON, "The spouse identified in the scenario"),
                "head_of_household": (BOOL, "Head of household under section 2(b)"),
                "sara_unadjusted_base": (
                    BOOL,
                    "SARA basic amount with no inflation adjustment supplied",
                ),
                "taxpayer_itemizes": (BOOL, "Taxpayer itemizes deductions in the same year"),
                "spouse_itemizes": (BOOL, "Spouse itemizes deductions in the same year"),
                "household_base_applies": (BOOL, "Section 63(c)(2)(B) base amount applies"),
                "household_base_usd": (INT, "Basic standard deduction under 63(c)(2)(B) in USD"),
                "standard_deduction_excluded": (BOOL, "Excluded by section 63(c)(6)(A)"),
            }
        ),
        rules=(
            filing_modes,
            Rule(
                rule_id="joint_excludes_head_of_household",
                name="Joint filer cannot qualify as head of household in the registered scope",
                assertion=implies(Expr.ref("joint_return"), negate(Expr.ref("head_of_household"))),
                provenance=(
                    span(sources, "section2", "is not married at the close of his taxable year"),
                    span(sources, "section7703", "who files a separate return"),
                ),
            ),
            Rule(
                rule_id="head_of_household_base",
                name="Section 63(c)(2)(B) with the published SARA base-amount convention",
                assertion=equal(
                    Expr.ref("household_base_applies"),
                    conjunction(Expr.ref("head_of_household"), Expr.ref("sara_unadjusted_base")),
                ),
                provenance=(span(sources, "section63", "(B) $4,400"),),
            ),
            Rule(
                rule_id="head_of_household_amount",
                name="Base deduction for a head of household",
                assertion=implies(
                    Expr.ref("household_base_applies"),
                    dollars("household_base_usd", HEAD_OF_HOUSEHOLD_BASE_USD),
                ),
                provenance=(span(sources, "section63", "(B) $4,400"),),
            ),
            Rule(
                rule_id="separate_itemization_exclusion",
                name="Section 63(c)(6)(A) applies when either spouse itemizes",
                assertion=equal(
                    Expr.ref("standard_deduction_excluded"),
                    conjunction(
                        Expr.ref("married"),
                        Expr.ref("separate_return"),
                        negate(equal(Expr.ref("taxpayer"), Expr.ref("spouse"))),
                        disjunction(Expr.ref("taxpayer_itemizes"), Expr.ref("spouse_itemizes")),
                    ),
                ),
                provenance=(
                    span(sources, "section63", "(A) a married individual filing a separate"),
                ),
            ),
        ),
    )
    section68_a = span(sources, "section68", "(A) $300,000")
    section68_d = span(sources, "section68", "(D) 1/2 the amount")
    section68_f = span(sources, "section68", "This section shall not apply to any taxable year")
    policy68 = PolicyModule(
        module_id="sara_section68",
        source_document_ids=("section68",),
        declarations=declarations(
            common
            | {
                "surviving_spouse": (BOOL, "Surviving spouse for the year under section 2(a)"),
                "filing_choice_complete": (
                    BOOL,
                    "The scenario restricts filing to joint or separate",
                ),
                "amount_a_applies": (BOOL, "Section 68(b)(1)(A) applies"),
                "amount_d_applies": (BOOL, "Section 68(b)(1)(D) applies"),
                "amount_a_usd": (INT, "Applicable amount under subparagraph (A) in USD"),
                "amount_d_usd": (INT, "Applicable amount under subparagraph (D) in USD"),
                "suspension_applies": (BOOL, "Section 68(f) suspends the limitation for this year"),
                "agi_usd": (INT, "Adjusted gross income in USD"),
                "a_threshold_exceeded": (BOOL, "Section 68(a) reduction triggers in the (A) band"),
            }
        ),
        rules=(
            filing_modes,
            Rule(
                rule_id="complete_filing_choice",
                name="Registered two-way filing assumption only when declared in the premise",
                assertion=implies(
                    Expr.ref("filing_choice_complete"),
                    disjunction(Expr.ref("joint_return"), Expr.ref("separate_return")),
                ),
            ),
            Rule(
                rule_id="applicable_amount_A",
                name="Joint return or surviving spouse qualifies under subparagraph (A)",
                assertion=equal(
                    Expr.ref("amount_a_applies"),
                    disjunction(Expr.ref("joint_return"), Expr.ref("surviving_spouse")),
                ),
                provenance=(section68_a,),
            ),
            Rule(
                rule_id="amount_A_usd",
                name="Subparagraph (A) applicable amount",
                assertion=implies(
                    Expr.ref("amount_a_applies"), dollars("amount_a_usd", AMOUNT_A_USD)
                ),
                provenance=(section68_a,),
            ),
            Rule(
                rule_id="applicable_amount_D",
                name="Married separate filer qualifies under subparagraph (D)",
                assertion=equal(
                    Expr.ref("amount_d_applies"),
                    conjunction(Expr.ref("married"), Expr.ref("separate_return")),
                ),
                provenance=(section68_d,),
            ),
            Rule(
                rule_id="amount_D_usd",
                name="Subparagraph (D) applicable amount is half of the subparagraph (A) amount",
                assertion=implies(
                    Expr.ref("amount_d_applies"), dollars("amount_d_usd", AMOUNT_D_USD)
                ),
                provenance=(section68_a, section68_d),
            ),
            Rule(
                rule_id="section_68_suspension",
                name="Calendar years 2018 through 2025 lie in the suspension interval",
                assertion=equal(
                    Expr.ref("suspension_applies"),
                    conjunction(
                        Expr(op=ExprOp.GE, left=Expr.ref("tax_year"), right=Expr.integer(2018)),
                        Expr(op=ExprOp.LE, left=Expr.ref("tax_year"), right=Expr.integer(2025)),
                    ),
                ),
                provenance=(section68_f,),
            ),
            Rule(
                rule_id="threshold_trigger_A",
                name="Section 68(a) triggering condition within the (A) bracket",
                assertion=equal(
                    Expr.ref("a_threshold_exceeded"),
                    conjunction(
                        Expr.ref("amount_a_applies"),
                        negate(Expr.ref("suspension_applies")),
                        Expr(
                            op=ExprOp.GT, left=Expr.ref("agi_usd"), right=Expr.ref("amount_a_usd")
                        ),
                    ),
                ),
                provenance=(
                    span(
                        sources,
                        "section68",
                        "In the case of an individual whose adjusted gross income",
                    ),
                    section68_a,
                    section68_f,
                ),
            ),
        ),
    )
    return {"section63": policy63, "section68": policy68}


@dataclass(frozen=True)
class Case:
    case_id: str
    section: str
    facts: dict[str, bool | int | str]
    conclusion: Expr
    interpretation: str
    expected_control: Finding | None = None


def training_cases() -> tuple[Case, ...]:
    base = conjunction(
        Expr.ref("household_base_applies"),
        dollars("household_base_usd", HEAD_OF_HOUSEHOLD_BASE_USD),
    )
    exclusion = Expr.ref("standard_deduction_excluded")
    suspension = Expr.ref("suspension_applies")
    amount_a = conjunction(Expr.ref("amount_a_applies"), dollars("amount_a_usd", AMOUNT_A_USD))
    amount_d = conjunction(Expr.ref("amount_d_applies"), dollars("amount_d_usd", AMOUNT_D_USD))
    return (
        Case(
            "s63_c_2_B_pos",
            "section63",
            {"tax_year": 2017, "head_of_household": True, "sara_unadjusted_base": True},
            base,
            "The scenario supplies head-of-household status. Use the SARA base-amount branch "
            "because the training fixture supplies no adjustment result.",
        ),
        Case(
            "s63_c_2_B_neg",
            "section63",
            {"tax_year": 2017, "married": True, "joint_return": True, "sara_unadjusted_base": True},
            base,
            "The joint return excludes the head-of-household category in this scope.",
        ),
        Case(
            "s63_c_6_A_pos",
            "section63",
            {
                "tax_year": 2017,
                "married": True,
                "separate_return": True,
                "spouse": "bob",
                "spouse_itemizes": True,
            },
            exclusion,
            "The SARA scenario's allowed itemized deduction for Bob is evidence that the "
            "named spouse itemizes. Its dollar amount is irrelevant to the exclusion.",
        ),
        Case(
            "s63_c_6_A_neg",
            "section63",
            {"tax_year": 2017, "married": True, "joint_return": True, "spouse": "bob"},
            exclusion,
            "The joint return rules out separate filing. Itemization remains open.",
        ),
        Case(
            "s68_f_pos",
            "section68",
            {"tax_year": 2018},
            suspension,
            "The calendar year starts in the section 68(f) interval.",
        ),
        Case(
            "s68_f_neg",
            "section68",
            {"tax_year": 2014},
            suspension,
            "The calendar year starts before the section 68(f) interval.",
        ),
        Case(
            "s68_b_1_A_pos",
            "section68",
            {"tax_year": 2016, "surviving_spouse": True},
            amount_a,
            "The scenario supplies surviving-spouse status for Alice.",
        ),
        Case(
            "s68_b_1_A_neg",
            "section68",
            {"tax_year": 2016, "married": True, "joint_return": False},
            Expr.ref("amount_a_applies"),
            "The scenario explicitly rules out a joint return. The focused rules leave "
            "surviving-spouse status open because the scenario gives no spouse history.",
        ),
        Case(
            "s68_b_1_D_pos",
            "section68",
            {
                "tax_year": 2016,
                "married": True,
                "joint_return": False,
                "filing_choice_complete": True,
            },
            amount_d,
            "Use SARA's filed-return scope for this case. The explicit absence of joint filing "
            "selects separate filing within the registered joint-or-separate assumption.",
        ),
        Case(
            "s68_b_1_D_neg",
            "section68",
            {"tax_year": 2016, "married": False},
            Expr.ref("amount_d_applies"),
            "The explicit unmarried fact excludes the category.",
        ),
    )


def controls() -> tuple[Case, ...]:
    threshold = Expr.ref("a_threshold_exceeded")
    suspension = Expr.ref("suspension_applies")
    a_case = {"tax_year": 2017, "surviving_spouse": True}
    return (
        Case(
            "threshold_equal",
            "section68",
            a_case | {"agi_usd": AMOUNT_A_USD},
            threshold,
            "Income equal to the applicable amount does not trigger the rule.",
            Finding.INVALID,
        ),
        Case(
            "threshold_plus_one",
            "section68",
            a_case | {"agi_usd": AMOUNT_A_USD + 1},
            threshold,
            "One dollar over the amount triggers the rule.",
            Finding.VALID,
        ),
        Case(
            "exception_over_threshold",
            "section68",
            a_case | {"tax_year": 2018, "agi_usd": AMOUNT_A_USD + 1},
            threshold,
            "A satisfied suspension overrides the otherwise applicable trigger.",
            Finding.INVALID,
        ),
        Case(
            "exception_last_year",
            "section68",
            {"tax_year": 2025},
            suspension,
            "The final year of the suspension is included.",
            Finding.VALID,
        ),
        Case(
            "exception_first_year_after",
            "section68",
            {"tax_year": 2026},
            suspension,
            "The next year is outside the suspension.",
            Finding.INVALID,
        ),
        Case(
            "missing_income",
            "section68",
            a_case,
            threshold,
            "Without the income fact, models exist on both sides of the threshold.",
            Finding.SATISFIABLE_BUT_NOT_ENTAILED,
        ),
        Case(
            "missing_filing_completion",
            "section68",
            {"tax_year": 2016, "married": True, "joint_return": False},
            Expr.ref("amount_d_applies"),
            "Separate filing stays open despite known non-joint status when filing options "
            "are incomplete.",
            Finding.SATISFIABLE_BUT_NOT_ENTAILED,
        ),
        Case(
            "reversed_polarity",
            "section68",
            a_case | {"agi_usd": AMOUNT_A_USD + 1},
            negate(threshold),
            "The negated claim is refuted under the same facts as threshold_plus_one.",
            Finding.INVALID,
        ),
        Case(
            "own_itemization_exception",
            "section63",
            {
                "tax_year": 2017,
                "married": True,
                "separate_return": True,
                "spouse": "bob",
                "taxpayer_itemizes": True,
            },
            Expr.ref("standard_deduction_excluded"),
            "Taxpayer itemization alone satisfies the separate-return exclusion.",
            Finding.VALID,
        ),
    )


def source_claim(case_id: str, raw: str) -> tuple[str, str, SourceRef]:
    start = raw.index("% Question\n") + len("% Question\n")
    stop = raw.index("\n% Facts", start)
    body = " ".join(
        line.removeprefix("% ").strip() for line in raw[start:stop].splitlines()
    ).strip()
    question, label = body.rsplit(" ", 1)
    if label not in {"Entailment", "Contradiction"}:
        raise ValueError("Expected an official binary question")
    return (
        question,
        label.lower(),
        SourceRef(span_id=case_id, start=start, end=raw.rindex(label, start, stop)),
    )


def load(archive: Path, cases: tuple[Case, ...]) -> tuple[dict, dict]:
    raw = archive.read_bytes()
    if sha256(raw).hexdigest() != RELEASE_SHA256:
        raise ValueError("Archive does not match pinned SARA 3.1 bytes")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as data:

        def read(relative: str) -> str:
            file = data.extractfile(f"{RELEASE_ROOT}/{relative}")
            if file is None:
                raise ValueError(f"Missing SARA file: {relative}")
            with file:
                return file.read().decode("utf-8")

        training = set(read("splits/train").splitlines())
        selected = {case.case_id for case in cases}
        if not selected <= training or len(selected) != len(cases):
            raise ValueError("S1 requires distinct official training cases")
        statute_sources = {
            section: read(f"statutes/source/{section}")
            for section in ("section2", "section63", "section68", "section7703")
        }
        case_sources = {case_id: read(f"cases/{case_id}.pl") for case_id in sorted(selected)}
        return statute_sources, case_sources


def make_claim(case: Case, text: str, source: SourceRef | None) -> Claim:
    facts = {"taxpayer": "alice"} | case.facts
    literals = []
    for name, value in facts.items():
        if type(value) is bool:
            literal = Expr.boolean(value)
        elif type(value) is int:
            literal = Expr.integer(value)
        else:
            literal = Expr.enum_value("person", value)
        literals.append(equal(Expr.ref(name), literal))
    return Claim(
        claim_id=case.case_id,
        premise=conjunction(*literals),
        conclusion=case.conclusion,
        source_text=text,
        source_spans=(source,) if source else (),
    )


SCORED_FINDINGS = {
    Finding.VALID: ("entailed", True),
    Finding.INVALID: ("refuted", False),
    Finding.SATISFIABLE_BUT_NOT_ENTAILED: ("open", False),
}


def run(archive: Path, reference: Path, output: Path) -> dict:
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Use a fresh SARA output path: {output}")
    reference_raw = reference.read_bytes()
    reference_data = json.loads(reference_raw)
    if reference_data["archive_sha256"] != RELEASE_SHA256:
        raise ValueError("Reference receipt belongs to a different archive")
    training, synthetic = training_cases(), controls()
    sources, training_text = load(archive, training)
    documents = policies(sources)
    case_targets = {case_id: source_claim(case_id, raw) for case_id, raw in training_text.items()}
    case_rows = []
    control_rows = []
    for section, policy in documents.items():
        selected = [case for case in (*training, *synthetic) if case.section == section]
        claims = tuple(
            make_claim(case, case_targets[case.case_id][0], case_targets[case.case_id][2])
            if case.case_id in case_targets
            else make_claim(case, case.interpretation, None)
            for case in selected
        )
        findings = verify_many(policy, claims, timeout_ms=TIMEOUT_MS)
        for case, claim, result in zip(selected, claims, findings, strict=True):
            record = {
                "case_id": case.case_id,
                "section": case.section,
                "interpretation": case.interpretation,
                "facts": case.facts,
                "claim": claim.model_dump(mode="json"),
                "verification": result.model_dump(mode="json"),
            }
            if case.expected_control is not None:
                control_rows.append(
                    record
                    | {
                        "expected_finding": case.expected_control.value,
                        "matches": result.independently_validated
                        and result.finding == case.expected_control,
                    }
                )
                continue
            published_label = case_targets[case.case_id][1]
            reference_result = reference_data["cases"].get(case.case_id, {})
            expected = published_label == "entailment"
            logical_answer, projected = ("unresolved", None)
            if result.independently_validated:
                logical_answer, projected = SCORED_FINDINGS.get(
                    result.finding, (logical_answer, projected)
                )
            case_rows.append(
                record
                | {
                    "label": published_label,
                    "reference_entails": reference_result.get("reference_entails"),
                    "reference_matches_label": (
                        reference_result.get("label") == published_label
                        and reference_result.get("reference_entails") is expected
                    ),
                    "entailment_task_prediction": projected,
                    "projection_matches_label": projected is expected,
                    "logical_answer": logical_answer,
                }
            )
    summary = {
        "training_cases": len(case_rows),
        "reference_matches": sum(row["reference_matches_label"] for row in case_rows),
        "benchmark_matches": sum(row["projection_matches_label"] for row in case_rows),
        "logical_answers": dict(Counter(row["logical_answer"] for row in case_rows)),
        "controls": len(control_rows),
        "controls_passed": sum(row["matches"] for row in control_rows),
    }
    summary["qualified"] = summary["reference_matches"] == summary["benchmark_matches"] == len(
        training
    ) and summary["controls_passed"] == len(synthetic)
    manifest = {
        "protocol": "sara-3.1-training-qualification-v1",
        "release_url": RELEASE_URL,
        "release_sha256": RELEASE_SHA256,
        "reference_receipt_sha256": sha256(reference_raw).hexdigest(),
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "sources_sha256": {
            section: sha256(text.encode()).hexdigest() for section, text in sources.items()
        },
        "training_case_sha256": {
            case: sha256(text.encode()).hexdigest() for case, text in training_text.items()
        },
        "python": platform.python_version(),
        "policyproof": version("policyproof"),
        "z3": version("z3-solver"),
        "timeout_ms": TIMEOUT_MS,
        "binary_projection": "Validated entailment is positive. Validated refutation and validated "
        "open findings are separately retained and both project to non-entailment for SARA scoring.",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".sara-control-") as directory:
        stage = Path(directory) / "run"
        stage.mkdir()
        artifacts = {
            "policies": {
                section: model.model_dump(mode="json") for section, model in documents.items()
            },
            "training": case_rows,
            "controls": control_rows,
            "summary": summary,
            "manifest": manifest,
        }
        output_hashes = {}
        for name, data in artifacts.items():
            raw = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()
            (stage / f"{name}.json").write_bytes(raw)
            output_hashes[f"{name}.json"] = sha256(raw).hexdigest()
        (stage / "sha256.json").write_text(json.dumps(output_hashes, sort_keys=True) + "\n")
        stage.rename(output)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    summary = run(args.archive, args.reference, args.output)
    print(json.dumps(summary, sort_keys=True))
    if not summary["qualified"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
