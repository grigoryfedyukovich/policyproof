"""Compare minimum course selections against exhaustive synthetic controls."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations, product
from pathlib import Path
from platform import python_version
from tempfile import TemporaryDirectory

from app.dsl.ast import (
    BOOL,
    INT,
    Claim,
    Expr,
    ExprOp,
    PolicyModule,
    Rule,
    Sort,
    SymbolBounds,
    SymbolDecl,
)
from app.verifier.batch import verify_many
from app.verifier.models import Finding

AREAS = ("software", "systems", "theory", "ai_ml")
GRADES = ("C+", "B-", "B", "B+", "A")
MINIMUM_COURSES = 10
MINIMUM_CREDITS = 30
MINIMUM_HIGH_GRADES = 6
MAXIMUM_OUTSIDE = 1
TIMEOUT_MS = 2_000


@dataclass(frozen=True)
class Course:
    course_id: str
    credits: int = 3
    grades: tuple[str, ...] = ("B",)
    area: str | None = None
    repeat_credit: str | None = None
    excluded: bool = False
    outside: bool = False
    approved: bool | None = None


@dataclass(frozen=True)
class Fixture:
    name: str
    edition: str
    courses: tuple[Course, ...]


def fixtures() -> tuple[Fixture, ...]:
    grades = ("B+",) * 6 + ("B-", "B", "B", "B")
    base = tuple(
        Course(
            f"synthetic-2026-c{index + 1:02}",
            area=AREAS[index] if index < len(AREAS) else None,
            grades=(grade,),
        )
        for index, grade in enumerate(grades)
    )

    def changed(name: str, index: int, **updates: object) -> Fixture:
        courses = (*base[:index], replace(base[index], **updates), *base[index + 1 :])
        return Fixture(name, "2025-26", courses)

    repeat = replace(base[9], repeat_credit="same-credit")
    repeat_alt = Course("synthetic-2026-c11", repeat_credit="same-credit")
    short_credit = (*base[:9], replace(base[9], credits=2))
    return (
        Fixture("at_grade_thresholds", "2025-26", base),
        Fixture(
            "repeat_credit_required",
            "2025-26",
            (*base[:8], replace(base[8], repeat_credit="same-credit"), repeat),
        ),
        Fixture("repeat_credit_alternative", "2025-26", (*base[:9], repeat, repeat_alt)),
        changed("excluded_required_course", 9, excluded=True),
        changed("approved_outside_course", 9, outside=True, approved=True),
        changed("unapproved_outside_course", 9, outside=True, approved=False),
        changed("unknown_outside_approval", 9, outside=True),
        changed("below_course_grade", 6, grades=("C+",)),
        changed("below_high_grade", 5, grades=("B",)),
        changed("missing_high_grade", 5, grades=("B", "B+")),
        Fixture(
            "credit_bound_eleven",
            "2025-26",
            (
                *short_credit,
                Course("synthetic-2026-c11", credits=2, outside=True, approved=True),
                Course("synthetic-2026-c12", credits=2, outside=True, approved=True),
            ),
        ),
        Fixture(
            "ai_ml_substitutes_for_theory",
            "2026-27",
            (*base[:2], replace(base[2], area=None), *base[3:]),
        ),
    )


def completions(courses: tuple[Course, ...]) -> Iterator[tuple[Course, ...]]:
    options = [
        tuple(
            replace(course, grades=(grade,), approved=approval)
            for grade, approval in product(
                course.grades,
                (False, True) if course.outside and course.approved is None else (course.approved,),
            )
        )
        for course in courses
    ]
    return product(*options)


def symbol(name: str, sort: Sort = BOOL, bounds: SymbolBounds | None = None) -> SymbolDecl:
    return SymbolDecl(symbol_id=name, name=name, sort=sort, description=name, bounds=bounds)


def total(weights: tuple[int, ...]) -> Expr:
    terms = tuple(
        Expr(op=ExprOp.MUL, args=(Expr.ref(f"count_{i}"), Expr.integer(weight)))
        for i, weight in enumerate(weights)
        if weight
    )
    return Expr(op=ExprOp.ADD, args=terms) if terms else Expr.integer(0)


def policy_for(edition: str, courses: tuple[Course, ...]) -> PolicyModule:
    chosen = tuple(Expr.ref(f"chosen_{i}") for i in range(len(courses)))
    units = SymbolBounds(minimum="0", maximum="1")
    declarations = tuple(
        declaration
        for i in range(len(courses))
        for declaration in (symbol(f"chosen_{i}"), symbol(f"count_{i}", INT, units))
    )
    indicators = tuple(
        Expr(
            op=ExprOp.EQ,
            left=selected,
            right=Expr(op=ExprOp.EQ, left=Expr.ref(f"count_{i}"), right=Expr.integer(1)),
        )
        for i, selected in enumerate(chosen)
    )
    coverage = tuple(
        Expr(
            op=ExprOp.OR,
            args=tuple(
                selected for c, selected in zip(courses, chosen, strict=True) if c.area == area
            ),
        )
        for area in AREAS
    )
    area_requirement = Expr(op=ExprOp.AND, args=coverage[:3])
    if edition == "2026-27":
        area_requirement = Expr(
            op=ExprOp.OR,
            args=tuple(Expr(op=ExprOp.AND, args=group) for group in combinations(coverage, 3)),
        )
    excluded = tuple(
        Expr(op=ExprOp.NOT, arg=selected)
        for course, selected in zip(courses, chosen, strict=True)
        if course.excluded or course.grades[0] == "C+" or (course.outside and not course.approved)
    )
    repeats = tuple(
        Expr(op=ExprOp.NOT, arg=Expr(op=ExprOp.AND, args=(chosen[left], chosen[right])))
        for left, right in combinations(range(len(courses)), 2)
        if courses[left].repeat_credit is not None
        and courses[left].repeat_credit == courses[right].repeat_credit
    )
    limits = (
        (total((1,) * len(courses)), ExprOp.GE, MINIMUM_COURSES),
        (total(tuple(c.credits for c in courses)), ExprOp.GE, MINIMUM_CREDITS),
        (
            total(tuple(int(c.grades[0] in ("B+", "A")) for c in courses)),
            ExprOp.GE,
            MINIMUM_HIGH_GRADES,
        ),
        (total(tuple(int(c.outside) for c in courses)), ExprOp.LE, MAXIMUM_OUTSIDE),
    )
    requirements = (
        *(Expr(op=op, left=value, right=Expr.integer(bound)) for value, op, bound in limits),
        area_requirement,
        *excluded,
        *repeats,
    )
    return PolicyModule(
        module_id=f"course_control_{edition}",
        declarations=(*declarations, symbol("qualifies")),
        rules=(
            Rule(
                rule_id="indicators",
                name="Count each selected course once",
                assertion=Expr(op=ExprOp.AND, args=indicators),
            ),
            Rule(
                rule_id="qualification",
                name="Synthetic course requirements",
                assertion=Expr(
                    op=ExprOp.EQ,
                    left=Expr.ref("qualifies"),
                    right=Expr(op=ExprOp.AND, args=requirements),
                ),
            ),
        ),
    )


def qualifies(edition: str, selection: tuple[Course, ...]) -> bool:
    """Replay a selection using course facts and the synthetic constraints."""
    if any(c.excluded or GRADES.index(c.grades[0]) < GRADES.index("B-") for c in selection):
        return False
    outside = [c for c in selection if c.outside]
    if len(outside) > MAXIMUM_OUTSIDE or any(c.approved is not True for c in outside):
        return False
    repeats = [c.repeat_credit for c in selection if c.repeat_credit is not None]
    areas = {c.area for c in selection if c.area is not None}
    area_pass = len(areas) >= 3 if edition == "2026-27" else set(AREAS[:3]) <= areas
    return (
        len(repeats) == len(set(repeats))
        and len(selection) >= MINIMUM_COURSES
        and sum(c.credits for c in selection) >= MINIMUM_CREDITS
        and sum(GRADES.index(c.grades[0]) >= GRADES.index("B+") for c in selection)
        >= MINIMUM_HIGH_GRADES
        and area_pass
    )


def exhaustive_minimum(edition: str, courses: tuple[Course, ...]) -> tuple[int | None, int]:
    minimum = None
    for mask in range(1 << len(courses)):
        selected = tuple(course for index, course in enumerate(courses) if mask & (1 << index))
        if qualifies(edition, selected) and (minimum is None or len(selected) < minimum):
            minimum = len(selected)
    return minimum, 1 << len(courses)


def compare(edition: str, courses: tuple[Course, ...]) -> dict:
    policy = policy_for(edition, courses)
    fixed_claim = Claim(
        claim_id="all_attempts_fixed",
        premise=Expr(
            op=ExprOp.AND, args=tuple(Expr.ref(f"chosen_{i}") for i in range(len(courses)))
        ),
        conclusion=Expr.ref("qualifies"),
        source_text="The fixed set containing every listed course meets the control requirements.",
    )
    cardinality = total((1,) * len(courses))
    bound_claims = tuple(
        Claim(
            claim_id=f"no_selection_at_most_{bound}",
            premise=Expr(op=ExprOp.LE, left=cardinality, right=Expr.integer(bound)),
            conclusion=Expr(op=ExprOp.NOT, arg=Expr.ref("qualifies")),
            source_text=f"No qualifying selection has at most {bound} counted courses.",
        )
        for bound in range(len(courses) + 1)
    )
    claims = (fixed_claim, *bound_claims)
    fixed, *bounds = verify_many(policy, claims, timeout_ms=TIMEOUT_MS)
    fixed_value = {Finding.VALID: True, Finding.INVALID: False}.get(fixed.finding)
    reference_fixed = qualifies(edition, courses)
    reference_minimum, subset_count = exhaustive_minimum(edition, courses)
    minimum = None
    witness = None
    checked_bounds = []
    for bound, result in enumerate(bounds):
        expected = reference_minimum is not None and reference_minimum <= bound
        possible = {
            Finding.VALID: False,
            Finding.SATISFIABLE_BUT_NOT_ENTAILED: True,
        }.get(result.finding)
        validated = result.independently_validated
        if possible:
            assignment = result.evidence.refutes_conclusion or {}
            selected = tuple(
                c for i, c in enumerate(courses) if assignment.get(f"chosen_{i}") is True
            )
            validated &= (
                all(type(assignment.get(f"chosen_{i}")) is bool for i in range(len(courses)))
                and len(selected) <= bound
                and qualifies(edition, selected)
            )
            if minimum is None:
                minimum = bound
                witness = [c.course_id for c in selected]
                validated &= len(selected) == bound
        checked_bounds.append(validated and possible is expected)
    matched = (
        fixed.independently_validated
        and fixed_value is reference_fixed
        and minimum == reference_minimum
        and all(checked_bounds)
    )
    return {
        "courses": [asdict(course) for course in courses],
        "policy": policy.model_dump(mode="json"),
        "claims": [claim.model_dump(mode="json") for claim in claims],
        "results": [result.model_dump(mode="json") for result in (fixed, *bounds)],
        "fixed_meets_requirements": fixed_value,
        "reference_fixed": reference_fixed,
        "minimum_courses": minimum,
        "reference_minimum": reference_minimum,
        "smallest_selection": witness,
        "reference_subsets": subset_count,
        "matched": matched,
    }


def combined_outcome(values: set[bool | None]) -> str:
    return {
        frozenset({True}): "ENTAILED",
        frozenset({False}): "REFUTED",
    }.get(frozenset(values), "OPEN")


def run(output: Path) -> dict:
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Use a new output directory: {output}")
    records = []
    for fixture in fixtures():
        outcomes = [compare(fixture.edition, courses) for courses in completions(fixture.courses)]
        matched = all(result["matched"] for result in outcomes)
        fixed = combined_outcome({row["fixed_meets_requirements"] for row in outcomes})
        selectable = combined_outcome({row["minimum_courses"] is not None for row in outcomes})
        records.append(
            {
                "fixture": asdict(fixture),
                "completions": outcomes,
                "fixed": fixed if matched else "UNVERIFIED",
                "selectable": selectable if matched else "UNVERIFIED",
                "matched": matched,
            }
        )
    summary = {
        "fixtures": len(records),
        "completions": sum(len(row["completions"]) for row in records),
        "matched_fixtures": sum(row["matched"] for row in records),
        "subsets_checked": sum(
            result["reference_subsets"] for row in records for result in row["completions"]
        ),
        "fixed_open": [row["fixture"]["name"] for row in records if row["fixed"] == "OPEN"],
        "selectable_open": [
            row["fixture"]["name"] for row in records if row["selectable"] == "OPEN"
        ],
        "qualified": len(records) == 12 and all(row["matched"] for row in records),
    }
    raw = "".join(json.dumps(row, sort_keys=True) + "\n" for row in records).encode()
    manifest = {
        "protocol": "synthetic-course-selection-v1",
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "runtime": {
            "python": python_version(),
            "policyproof": version("policyproof"),
            "z3": version("z3-solver"),
        },
        "timeout_ms": TIMEOUT_MS,
        "model_generations": 0,
        "output_sha256": {"transcripts.jsonl": sha256(raw).hexdigest()},
        "summary": summary,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".course-control-") as temporary:
        stage = Path(temporary) / "run"
        stage.mkdir()
        (stage / "transcripts.jsonl").write_bytes(raw)
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        stage.rename(output)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    summary = run(parser.parse_args().output)
    print(json.dumps(summary, indent=2, sort_keys=True))
    if not summary["qualified"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
