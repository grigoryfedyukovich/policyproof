"""Exhaust the FSU Computer Science MS area requirements on four Booleans."""

from __future__ import annotations

import argparse
import csv
import io
import json
import platform
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations, product
from pathlib import Path
from tempfile import TemporaryDirectory

from app.dsl.ast import BOOL, Claim, Expr, ExprOp, PolicyModule, Rule, SourceRef, SymbolDecl
from app.verifier.batch import verify_many
from app.verifier.models import Finding, VerificationResult

AREAS = ("software", "systems", "theory", "ai_ml")
OLDER = "bulletin_2025_26"
NEWER = "bulletin_2026_27"
TIMEOUT_MS = 2_000
SOURCES = {
    OLDER: {
        "url": "https://www.registrar.fsu.edu/sites/default/files/documents/publications/Arts%20and%20Sciences.pdf#page=60",
        "scope": "Computer Science major, 2025–26 Arts and Sciences Bulletin, pp. 60–61",
        "excerpt": "at least one course from each of the following three core areas",
    },
    NEWER: {
        "url": "https://as.bulletin.fsu.edu/as-bulletin/compsci#graduate-studies",
        "scope": "Computer Science major, 2026–27 Arts and Sciences Bulletin, Graduate Studies",
        "excerpt": "at least three courses, covering at least three of the four core areas",
    },
    "department_program": {
        "url": "https://www.cs.fsu.edu/academics/graduate-programs/ms-in-computer-science/",
        "scope": "Computer Science major, department program page",
        "excerpt": "covering at least three of the four core areas",
    },
    "department_checklist": {
        "url": "https://www.cs.fsu.edu/academics/graduate-programs/ms-course-checklist/",
        "scope": "Course-based option, department checklist without a catalog year",
        "excerpt": "at least one course from each of the core areas: Software, Systems, Theory",
    },
}

type Profile = tuple[bool, ...]


def policies() -> tuple[PolicyModule, PolicyModule, PolicyModule]:
    inputs = tuple(
        SymbolDecl(symbol_id=area, name=area, sort=BOOL, description=f"Qualifying {area} course")
        for area in AREAS
    )
    terms = tuple(Expr.ref(area) for area in AREAS)
    older = Expr(op=ExprOp.AND, args=terms[:3])
    newer = Expr(
        op=ExprOp.OR,
        args=tuple(Expr(op=ExprOp.AND, args=group) for group in combinations(terms, 3)),
    )
    decisions = tuple(
        SymbolDecl(symbol_id=edition, name=edition, sort=BOOL, description="Area requirement met")
        for edition in (OLDER, NEWER)
    )
    rules = tuple(
        Rule(
            rule_id=f"areas_{edition}",
            name="Area requirement",
            assertion=Expr(op=ExprOp.EQ, left=Expr.ref(edition), right=formula),
            provenance=(SourceRef(span_id=edition, start=0, end=len(SOURCES[edition]["excerpt"])),),
        )
        for edition, formula in ((OLDER, older), (NEWER, newer))
    )
    return (
        PolicyModule(
            module_id=OLDER,
            source_document_ids=(OLDER,),
            declarations=(*inputs, decisions[0]),
            rules=(rules[0],),
        ),
        PolicyModule(
            module_id=NEWER,
            source_document_ids=(NEWER,),
            declarations=(*inputs, decisions[1]),
            rules=(rules[1],),
        ),
        PolicyModule(
            module_id="catalog_comparison",
            source_document_ids=(OLDER, NEWER),
            declarations=(*inputs, *decisions),
            rules=rules,
        ),
    )


def reference(profile: Profile) -> tuple[bool, bool]:
    software, systems, theory, _ = profile
    return software and systems and theory, sum(profile) >= 3


def profile_key(profile: Profile) -> str:
    return "".join(str(int(value)) for value in profile)


def claims_for(edition: str, profiles: tuple[Profile, ...]) -> tuple[Claim, ...]:
    return tuple(
        Claim(
            claim_id=f"{edition}_{profile_key(profile)}",
            premise=Expr(
                op=ExprOp.AND,
                args=tuple(
                    Expr(op=ExprOp.EQ, left=Expr.ref(area), right=Expr.boolean(value))
                    for area, value in zip(AREAS, profile, strict=True)
                ),
            ),
            conclusion=Expr.ref(edition),
            source_text=f"{edition} area coverage for profile {profile_key(profile)}",
        )
        for profile in profiles
    )


def supported_decision(result: VerificationResult) -> bool | None:
    if result.independently_validated:
        return {Finding.VALID: True, Finding.INVALID: False}.get(result.finding)
    return None


def jsonl(records: list[dict]) -> bytes:
    return "".join(json.dumps(record, sort_keys=True) + "\n" for record in records).encode()


def run(output: Path, reference_table: Path) -> dict:
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Use a new output directory: {output}")
    profiles = tuple(product((False, True), repeat=len(AREAS)))
    modules = policies()
    implication_claims = tuple(
        Claim(
            claim_id=f"{antecedent}_implies_{consequent}",
            premise=Expr.boolean(True),
            conclusion=Expr(
                op=ExprOp.IMPLIES, antecedent=Expr.ref(antecedent), consequent=Expr.ref(consequent)
            ),
            source_text=f"Every profile meeting the {antecedent} rule meets the {consequent} rule",
        )
        for antecedent, consequent in ((OLDER, NEWER), (NEWER, OLDER))
    )
    batches = (claims_for(OLDER, profiles), claims_for(NEWER, profiles), implication_claims)
    results = tuple(
        verify_many(module, claims, timeout_ms=TIMEOUT_MS)
        for module, claims in zip(modules, batches, strict=True)
    )
    older_results, newer_results, implication_results = results
    implication, converse = implication_results
    observed = {
        profile: (supported_decision(old), supported_decision(new))
        for profile, old, new in zip(profiles, older_results, newer_results, strict=True)
    }
    expected = {profile: reference(profile) for profile in profiles}
    matches = sum(
        actual is target
        for profile in profiles
        for actual, target in zip(observed[profile], expected[profile], strict=True)
    )
    reference_bytes = reference_table.read_bytes()
    frozen_reference = [
        [*AREAS, "program_area_pass", "checklist_area_pass"],
        *(
            [str(int(value)) for value in (*profile, new, old)]
            for profile, (old, new) in expected.items()
        ),
    ]
    reference_matches = (
        list(csv.reader(io.StringIO(reference_bytes.decode("utf-8")))) == frozen_reference
    )

    newer_only = [profile for profile, values in observed.items() if values == (False, True)]
    older_only = [profile for profile, values in observed.items() if values == (True, False)]
    witnesses = []
    for profile in newer_only:
        removals = [
            profile[:index] + (False,) + profile[index + 1 :]
            for index, present in enumerate(profile)
            if present
        ]
        verified = expected[profile] == (False, True) and all(
            observed[reduced] == expected[reduced] == (False, False) for reduced in removals
        )
        witnesses.append(
            {
                "profile": profile_key(profile),
                "areas": dict(zip(AREAS, profile, strict=True)),
                "single_area_removals": [profile_key(reduced) for reduced in removals],
                "independently_verified_minimal": verified,
            }
        )
    countermodel = converse.evidence.refutes_conclusion
    countermodel_matches = bool(
        countermodel
        and all(type(countermodel.get(area)) is bool for area in AREAS)
        and tuple(countermodel[area] for area in AREAS) in newer_only
        and countermodel.get(OLDER) is False
        and countermodel.get(NEWER) is True
    )
    summary = {
        "profiles": len(profiles),
        "planned_decisions": 2 * len(profiles),
        "matched_decisions": matches,
        "frozen_reference_matches": reference_matches,
        "older_pass": sum(values[0] is True for values in observed.values()),
        "newer_pass": sum(values[1] is True for values in observed.values()),
        "older_implies_newer": implication.finding.value,
        "newer_implies_older": converse.finding.value,
        "newer_only": [profile_key(profile) for profile in newer_only],
        "older_only": [profile_key(profile) for profile in older_only],
        "minimal_witnesses": sum(row["independently_verified_minimal"] for row in witnesses),
        "countermodel_matches": countermodel_matches,
        "qualified": (
            matches == 32
            and reference_matches
            and implication.finding is Finding.VALID
            and implication.independently_validated
            and converse.finding is Finding.SATISFIABLE_BUT_NOT_ENTAILED
            and converse.independently_validated
            and len(newer_only) == 3
            and not older_only
            and all(row["independently_verified_minimal"] for row in witnesses)
            and countermodel_matches
        ),
    }

    rows = io.StringIO(newline="")
    writer = csv.writer(rows, lineterminator="\n")
    writer.writerow(
        (
            "profile",
            *AREAS,
            "expected_2025_26",
            "expected_2026_27",
            "observed_2025_26",
            "observed_2026_27",
        )
    )
    for profile in profiles:
        writer.writerow(
            (profile_key(profile), *map(int, profile), *expected[profile], *observed[profile])
        )
    artifacts = {
        "policies.jsonl": jsonl([module.model_dump(mode="json") for module in modules]),
        "claims.jsonl": jsonl(
            [
                {"policy": module.module_id, **claim.model_dump(mode="json")}
                for module, claims in zip(modules, batches, strict=True)
                for claim in claims
            ]
        ),
        "decisions.jsonl": jsonl(
            [result.model_dump(mode="json") for batch in results for result in batch]
        ),
        "witnesses.jsonl": jsonl(witnesses),
        "summary.csv": rows.getvalue().encode(),
    }
    manifest = {
        "protocol": "fsu-ms-area-control-v1",
        "source_review_date": "2026-12-23",
        "sources": {
            key: {**source, "excerpt_sha256": sha256(source["excerpt"].encode()).hexdigest()}
            for key, source in SOURCES.items()
        },
        "scope": "Four-area coverage with distinct qualifying courses and other requirements fixed",
        "profile_order": AREAS,
        "reference_sha256": sha256(reference_bytes).hexdigest(),
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "runtime": {
            "python": platform.python_version(),
            **{package: version(package) for package in ("policyproof", "pydantic", "z3-solver")},
        },
        "solver_timeout_ms": TIMEOUT_MS,
        "model_generations": 0,
        "output_sha256": {name: sha256(raw).hexdigest() for name, raw in artifacts.items()},
        "summary": summary,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".fsu-area-control-") as temp:
        stage = Path(temp) / "run"
        stage.mkdir()
        for name, raw in artifacts.items():
            (stage / name).write_bytes(raw)
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        stage.rename(output)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    summary = run(args.output, args.reference)
    print(json.dumps(summary, indent=2, sort_keys=True))
    if not summary["qualified"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
