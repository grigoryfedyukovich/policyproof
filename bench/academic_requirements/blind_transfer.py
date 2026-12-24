"""Freeze, seal and score the bounded A3 academic transfer comparison."""

from __future__ import annotations

import argparse
import base64
import json
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

import z3
from app.compiler.evaluator import evaluate
from app.compiler.z3_compiler import compile_expr, compile_policy
from app.dsl.ast import (
    BOOL,
    INT,
    Expr,
    ExprOp,
    FrozenModel,
    PolicyModule,
    Rule,
    SymbolBounds,
    SymbolDecl,
)
from app.dsl.typecheck import validate_claim_expressions
from pydantic import Field, model_validator

PROTOCOL = "academic-blind-transfer-v1"
TIMEOUT_MS = 2_000
SIDES = ("left", "right")
DIRECT_PROMPT = (
    "Review the two scoped excerpts using the supplied course facts. The possible transcripts "
    "are all subsets of the listed courses. For each direction, report whether any transcript "
    "satisfies that side and fails the other. Supply one smallest witness when you find one, "
    "with the selected course IDs, all satisfied clause IDs on the accepted side, and one failed "
    "clause ID on the rejected side. Mark an unresolved direction abstain."
)
FORMAL_PROMPT = (
    "Translate each supplied clause once into a typed Boolean expression. Use only the course "
    "symbols in this packet. Each chosen symbol is Boolean and its count symbol is an integer "
    "fixed to 1 when chosen and 0 otherwise. All listed clauses must hold. Supply one expression "
    "per clause ID using the supplied expression schema. Use only the supplied excerpt and course facts."
)
type Id = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")]
type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type Arm = Literal["direct", "formal"]


class Course(FrozenModel):
    course_id: Id
    facts: str = Field(min_length=1)
    credits: int = Field(strict=True, gt=0, le=30)


class Document(FrozenModel):
    document_id: Id
    scope: str = Field(min_length=1)
    clauses: dict[Id, str] = Field(min_length=1)


class Pair(FrozenModel):
    pair_id: Id
    courses: tuple[Course, ...] = Field(min_length=1, max_length=12)
    left: Document
    right: Document

    @model_validator(mode="after")
    def unique_courses(self) -> Pair:
        if len(self.courses) != len({course.course_id for course in self.courses}):
            raise ValueError("Course IDs must be distinct within a pair")
        return self


class Settings(FrozenModel):
    model: str = Field(min_length=1)
    reasoning: str = Field(min_length=1)
    output_budget: int = Field(strict=True, gt=0)
    request_timeout_seconds: int = Field(strict=True, gt=0)


class Packet(FrozenModel):
    protocol: Literal["academic-blind-transfer-v1"] = PROTOCOL
    settings: Settings
    pairs: tuple[Pair, ...] = Field(min_length=6, max_length=6)

    @model_validator(mode="after")
    def unique_slots(self) -> Packet:
        if len({pair.pair_id for pair in self.pairs}) != 6:
            raise ValueError("Pair IDs must be unique")
        docs = {document.document_id for pair in self.pairs for document in (pair.left, pair.right)}
        if len(docs) != 12:
            raise ValueError("Every source excerpt must have exactly one translation slot")
        return self


class Source(FrozenModel):
    url: str = Field(pattern=r"^https://")
    edition: str = Field(min_length=1)


class Test(FrozenModel):
    ids: tuple[Id, ...]
    metric: Literal["courses", "credits"]
    relation: Literal["at_least", "at_most"]
    limit: int = Field(strict=True, ge=0)


type Clauses = dict[Id, tuple[tuple[Test, ...], ...]]


class Review(FrozenModel):
    reviewer: Id
    documents: dict[Id, Clauses]


class Cohort(FrozenModel):
    public: Packet
    programs: dict[Id, Id]
    sources: dict[Id, Source]
    reviews: tuple[Review, Review]


class Witness(FrozenModel):
    courses: tuple[Id, ...]
    satisfied: tuple[Id, ...]
    failed: Id


class Direction(FrozenModel):
    status: Literal["empty", "witness", "abstain"]
    witness: Witness | None = None

    @model_validator(mode="after")
    def evidence_shape(self) -> Direction:
        if (self.status == "witness") != (self.witness is not None):
            raise ValueError("Supply a witness exactly for a witness claim")
        return self


class Response(FrozenModel):
    packet_sha256: Digest
    author: Id


class Direct(Response):
    left: Direction
    right: Direction


class Translation(Response):
    clauses: dict[Id, Expr]


@dataclass(frozen=True)
class Reference:
    left: tuple[str, ...]
    right: tuple[str, ...]

    def difference(self, side: str) -> bool:
        return (
            not self.left and bool(self.right)
            if side == "left"
            else not self.right and bool(self.left)
        )


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def unique_object(items: list[tuple[str, object]]) -> dict:
    result = dict(items)
    if len(items) != len(result):
        raise ValueError("Duplicate JSON object keys")
    return result


def read_json(raw: bytes):
    return json.loads(raw, object_pairs_hook=unique_object)


def write(path: Path, value: object) -> str:
    raw = json_bytes(value)
    with path.open("xb") as stream:
        stream.write(raw)
    return digest(raw)


def engine_identity() -> dict[str, str | int]:
    return {
        "runner_sha256": digest(Path(__file__).read_bytes()),
        "policyproof": version("policyproof"),
        "z3": version("z3-solver"),
        "solver_timeout_ms": TIMEOUT_MS,
    }


def document_packets(packet: Packet) -> dict[Arm, dict[str, bytes]]:
    issued: dict[Arm, dict[str, bytes]] = {"direct": {}, "formal": {}}
    settings = packet.settings.model_dump(mode="json")
    for pair in packet.pairs:
        issued["direct"][pair.pair_id] = json_bytes(
            {
                "instructions": DIRECT_PROMPT,
                "response_schema": Direct.model_json_schema(),
                "settings": settings,
                **pair.model_dump(mode="json"),
            }
        )
        for document in (pair.left, pair.right):
            issued["formal"][document.document_id] = json_bytes(
                {
                    "settings": settings,
                    "instructions": FORMAL_PROMPT,
                    "response_schema": Translation.model_json_schema(),
                    "document": document.model_dump(mode="json"),
                    "courses": [
                        {
                            **course.model_dump(mode="json"),
                            "chosen": f"chosen_{i}",
                            "count": f"count_{i}",
                        }
                        for i, course in enumerate(pair.courses)
                    ],
                }
            )
    return issued


def failed_clauses(
    clauses: Clauses, selected: frozenset[str], credits: dict[str, int]
) -> tuple[str, ...]:
    def passes(test: Test) -> bool:
        counted = selected.intersection(test.ids)
        value = (
            len(counted) if test.metric == "courses" else sum(credits[course] for course in counted)
        )
        return value >= test.limit if test.relation == "at_least" else value <= test.limit

    return tuple(
        sorted(
            key
            for key, choices in clauses.items()
            if not any(all(passes(test) for test in alternative) for alternative in choices)
        )
    )


def independently_adjudicate(cohort: Cohort) -> dict[str, dict[str, int | None]]:
    pair_ids = {pair.pair_id for pair in cohort.public.pairs}
    documents = {doc.document_id for pair in cohort.public.pairs for doc in (pair.left, pair.right)}
    first, second = cohort.reviews
    if (
        cohort.programs.keys() != pair_ids
        or set(cohort.sources) != documents
        or len(set(cohort.programs.values())) != 3
        or first.reviewer == second.reviewer
        or set(first.documents) != documents
        or set(second.documents) != documents
    ):
        raise ValueError("Supply three programs, every source and two separate complete reviews")
    minima = {}
    for pair in cohort.public.pairs:
        credits = {course.course_id: course.credits for course in pair.courses}
        for review in cohort.reviews:
            for document in (pair.left, pair.right):
                clauses = review.documents[document.document_id]
                if clauses.keys() != document.clauses.keys() or any(
                    not set(test.ids) <= credits.keys()
                    for choices in clauses.values()
                    for option in choices
                    for test in option
                ):
                    raise ValueError("Reference clauses or known courses differ from the packet")
        pair_minima: dict[str, int | None] = dict.fromkeys(SIDES)
        for size in range(len(credits) + 1):
            for choice in combinations(credits, size):
                selected = frozenset(choice)
                outcome = ground_truth(first, pair, selected, credits)
                if outcome != ground_truth(second, pair, selected, credits):
                    raise ValueError(f"Independent clause assessments disagree for {pair.pair_id}")
                for side in SIDES:
                    if outcome.difference(side) and pair_minima[side] is None:
                        pair_minima[side] = size
        minima[pair.pair_id] = pair_minima
    if sum(any(size is not None for size in pair.values()) for pair in minima.values()) != 3:
        raise ValueError(
            "The frozen cohort must contain three different and three equivalent pairs"
        )
    return minima


def ground_truth(
    review: Review, pair: Pair, selected: frozenset[str], credits: dict[str, int]
) -> Reference:
    return Reference(
        failed_clauses(review.documents[pair.left.document_id], selected, credits),
        failed_clauses(review.documents[pair.right.document_id], selected, credits),
    )


def freeze(spec: Path, output: Path) -> dict:
    cohort = Cohort.model_validate(read_json(spec.read_bytes()))
    minima = independently_adjudicate(cohort)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".academic-transfer-") as temporary:
        stage = Path(temporary) / "run"
        stage.mkdir()
        packet_sha = write(stage / "packet.json", cohort.public.model_dump(mode="json"))
        for arm, packets in document_packets(cohort.public).items():
            (stage / arm).mkdir()
            for slot, raw in packets.items():
                (stage / arm / f"{slot}.json").write_bytes(raw)
        custody_sha = write(
            stage / "custody.json",
            {
                "protocol": PROTOCOL,
                "packet_sha256": packet_sha,
                "cohort": cohort.model_dump(mode="json"),
                "directional_minima": minima,
                "engine": engine_identity(),
            },
        )
        stage.rename(output)
    return {"packet_sha256": packet_sha, "custody_sha256": custody_sha}


def course_model(pair: Pair) -> PolicyModule:
    declarations = []
    rules = []
    for index, course in enumerate(pair.courses):
        choice = SymbolDecl(
            symbol_id=f"chosen_{index}",
            name=course.course_id,
            sort=BOOL,
            description="Course is counted",
        )
        count = SymbolDecl(
            symbol_id=f"count_{index}",
            name=f"count_{index}",
            sort=INT,
            bounds=SymbolBounds(minimum="0", maximum="1"),
            description="Unit indicator",
        )
        declarations.extend((choice, count))
        rules.append(
            Rule(
                rule_id=f"indicator_{index}",
                name=course.course_id,
                assertion=Expr(
                    op=ExprOp.EQ,
                    left=Expr.ref(choice.symbol_id),
                    right=Expr(op=ExprOp.EQ, left=Expr.ref(count.symbol_id), right=Expr.integer(1)),
                ),
            )
        )
    return PolicyModule(
        module_id=pair.pair_id, declarations=tuple(declarations), rules=tuple(rules)
    )


def formal_decision(pair: Pair, left: Translation, right: Translation) -> dict:
    if (
        left.clauses.keys() != pair.left.clauses.keys()
        or right.clauses.keys() != pair.right.clauses.keys()
    ):
        raise ValueError("A translation must supply one expression for every supplied clause ID")
    compiled = compile_policy(course_model(pair))
    conjunctions = tuple(
        Expr(op=ExprOp.AND, args=tuple(result.clauses.values())) for result in (left, right)
    )
    for expr in conjunctions:
        validate_claim_expressions(Expr.boolean(True), expr, compiled.env)
    solver = z3.Solver()
    solver.set(timeout=TIMEOUT_MS)
    solver.add(
        *compiled.base_constraints, *compiled.rule_constraints, *compiled.activations.values()
    )
    counts = z3.Sum([compiled.context.symbols[f"count_{i}"] for i in range(len(pair.courses))])
    terms = tuple(compile_expr(expr, compiled.context) for expr in conjunctions)
    answers = {}
    for index, side in enumerate(SIDES):
        conditions = (terms[index], z3.Not(terms[1 - index]))
        accepted, rejected = (left, right) if side == "left" else (right, left)
        checks = []
        direction = Direction(status="empty")
        for bound in range(len(pair.courses) + 1):
            check = solver.check(*conditions, counts <= bound)
            checks.append({"bound": bound, "solver_status": str(check)})
            if check == z3.unknown:
                checks[-1]["reason"] = solver.reason_unknown()
                direction = Direction(status="abstain")
                break
            if check != z3.sat:
                continue
            model = solver.model()
            selected = tuple(
                z3.is_true(
                    model.eval(compiled.context.symbols[f"chosen_{i}"], model_completion=True)
                )
                for i in range(len(pair.courses))
            )
            assignment = {f"chosen_{i}": value for i, value in enumerate(selected)}
            assignment.update({f"count_{i}": int(value) for i, value in enumerate(selected)})
            failed = sorted(
                key
                for key, clause in rejected.clauses.items()
                if evaluate(clause, assignment) is False
            )
            if (
                sum(selected) != bound
                or not failed
                or not all(
                    evaluate(clause, assignment) is True for clause in accepted.clauses.values()
                )
                or not all(
                    evaluate(rule.assertion, assignment) is True for rule in compiled.module.rules
                )
            ):
                checks[-1]["reason"] = "Independent DSL witness replay failed"
                direction = Direction(status="abstain")
            else:
                direction = Direction(
                    status="witness",
                    witness=Witness(
                        courses=tuple(
                            course.course_id
                            for course, present in zip(pair.courses, selected, strict=True)
                            if present
                        ),
                        satisfied=tuple(sorted(accepted.clauses)),
                        failed=failed[0],
                    ),
                )
            break
        answers[side] = {**direction.model_dump(mode="json"), "bound_checks": checks}
    return answers


def packet_from(path: Path) -> tuple[Packet, str]:
    raw = path.read_bytes()
    return Packet.model_validate(read_json(raw)), digest(raw)


def seal(packet_path: Path, arm: Arm, inbox: Path, output: Path) -> str:
    packet, packet_sha = packet_from(packet_path)
    if not inbox.is_dir():
        raise ValueError("The inbox must be a directory")
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    issued = document_packets(packet)[arm]
    bound: dict[str, Direct | Translation] = {}
    slots = {}
    for slot, body in issued.items():
        path = inbox / f"{slot}.json"
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            slots[slot] = {"status": "missing"}
            continue
        record = {"response_sha256": digest(raw), "response_b64": base64.b64encode(raw).decode()}
        try:
            schema = Direct if arm == "direct" else Translation
            response = schema.model_validate(read_json(raw))
            if response.packet_sha256 != digest(body):
                raise ValueError("Response is not bound to the issued slot bytes")
        except (UnicodeError, ValueError) as error:
            slots[slot] = {**record, "status": "invalid", "reason": str(error)}
            continue
        bound[slot] = response
        slots[slot] = {**record, "status": "accepted", "author": response.author}
    decisions = {}
    for pair in packet.pairs:
        if arm == "direct":
            response = bound.get(pair.pair_id)
            if not isinstance(response, Direct):
                decisions[pair.pair_id] = {"status": slots[pair.pair_id]["status"]}
                continue
            answers = {side: getattr(response, side).model_dump(mode="json") for side in SIDES}
        else:
            left = bound.get(pair.left.document_id)
            right = bound.get(pair.right.document_id)
            if not isinstance(left, Translation) or not isinstance(right, Translation):
                decisions[pair.pair_id] = {"status": "incomplete"}
                continue
            try:
                answers = formal_decision(pair, left, right)
            except (ArithmeticError, ValueError, TypeError, z3.Z3Exception) as error:
                decisions[pair.pair_id] = {"status": "invalid", "reason": str(error)}
                continue
        decisions[pair.pair_id] = {"status": "answered", "directions": answers}
    return write(
        output,
        {
            "protocol": PROTOCOL,
            "arm": arm,
            "packet_sha256": packet_sha,
            "engine": engine_identity(),
            "slots": slots,
            "decisions": decisions,
        },
    )


def verified_input(path: Path, expected_digest: str) -> dict:
    raw = path.read_bytes()
    if digest(raw) != expected_digest:
        raise ValueError(f"Frozen digest differs for {path.name}")
    return read_json(raw)


def score_direction(
    pair: Pair, review: Review, side: str, minimum: int | None, answer: dict
) -> dict:
    submitted = Direction.model_validate({key: answer[key] for key in ("status", "witness")})
    witness = submitted.witness
    if witness is None:
        return {
            "submitted": submitted.status,
            "verified": submitted.status == "empty" and minimum is None,
        }
    accepted = pair.left if side == "left" else pair.right
    credits = {course.course_id: course.credits for course in pair.courses}
    selected = frozenset(witness.courses)
    selection_valid = len(selected) == len(witness.courses) and selected <= credits.keys()
    satisfies = frozenset(witness.satisfied)
    clause_inventory_matches = (
        len(satisfies) == len(witness.satisfied) and satisfies == accepted.clauses.keys()
    )
    source_matches = False
    failed_clause_matches = False
    if selection_valid:
        reference = ground_truth(review, pair, selected, credits)
        source_matches = reference.difference(side)
        failed_clause_matches = witness.failed in (
            reference.right if side == "left" else reference.left
        )
    return {
        "submitted": "witness",
        "selection_valid": selection_valid,
        "direction_valid": source_matches,
        "satisfied_clauses_valid": clause_inventory_matches and source_matches,
        "failed_clause_valid": failed_clause_matches,
        "size": len(selected),
        "minimum_size": minimum,
        "verified": source_matches and clause_inventory_matches and failed_clause_matches,
    }


def score(
    packet_path: Path,
    custody_path: Path,
    custody_sha: str,
    direct_path: Path,
    direct_sha: str,
    formal_path: Path,
    formal_sha: str,
    output: Path,
) -> dict:
    packet, packet_sha = packet_from(packet_path)
    custody = verified_input(custody_path, custody_sha)
    engine = engine_identity()
    if (
        custody["protocol"] != PROTOCOL
        or custody["packet_sha256"] != packet_sha
        or custody["engine"] != engine
    ):
        raise ValueError("Custody belongs to a different packet or verifier identity")
    cohort = Cohort.model_validate(custody["cohort"])
    if cohort.public != packet:
        raise ValueError("Custody contains a different public packet")
    receipts = {
        "direct": verified_input(direct_path, direct_sha),
        "formal": verified_input(formal_path, formal_sha),
    }
    reviewers = {review.reviewer for review in cohort.reviews}
    issued = document_packets(packet)
    for arm, receipt in receipts.items():
        if (
            receipt["protocol"] != PROTOCOL
            or receipt["arm"] != arm
            or receipt["packet_sha256"] != packet_sha
            or receipt["engine"] != engine
            or receipt["slots"].keys() != issued[arm].keys()
            or set(receipt["decisions"]) != {pair.pair_id for pair in packet.pairs}
        ):
            raise ValueError("Arm receipt belongs to a different run, slots or verifier identity")
        authors = {
            slot["author"] for slot in receipt["slots"].values() if slot["status"] == "accepted"
        }
        if authors & reviewers:
            raise ValueError("A reference reviewer cannot author an arm response")
        reviewers.update(authors)

    rows = []
    for pair in packet.pairs:
        minima = custody["directional_minima"][pair.pair_id]
        different = any(size is not None for size in minima.values())
        arms = {}
        for arm, receipt in receipts.items():
            prediction = receipt["decisions"][pair.pair_id]
            answered = prediction["status"] == "answered"
            directions = (
                {
                    side: score_direction(
                        pair, cohort.reviews[0], side, minima[side], prediction["directions"][side]
                    )
                    for side in SIDES
                }
                if answered
                else {}
            )
            arms[arm] = {
                "status": prediction["status"],
                "directions": directions,
                "verified": answered and all(row["verified"] for row in directions.values()),
                "false_alarm": not different
                and any(row["submitted"] == "witness" for row in directions.values()),
            }
        direct, formal = arms["direct"], arms["formal"]
        additional = (
            different
            and formal["verified"]
            and direct["status"] == "answered"
            and not direct["verified"]
        )
        smaller = (
            different
            and direct["verified"]
            and formal["verified"]
            and any(
                formal["directions"][side]["size"] < direct["directions"][side]["size"]
                for side in SIDES
                if minima[side] is not None
            )
        )
        rows.append(
            {
                "pair_id": pair.pair_id,
                "program": cohort.programs[pair.pair_id],
                "reference_different": different,
                "reference_minima": minima,
                "arms": arms,
                "additional_verified_difference": additional,
                "smaller_shared_witness": smaller,
            }
        )
    expansions = sum(
        row["reference_different"] and row["arms"]["formal"]["verified"] for row in rows
    )
    false_alarms = sum(row["arms"]["formal"]["false_alarm"] for row in rows)
    adds_value = any(
        row["additional_verified_difference"] or row["smaller_shared_witness"] for row in rows
    )
    result = {
        "protocol": PROTOCOL,
        "packet_sha256": packet_sha,
        "custody_sha256": custody_sha,
        "direct_sha256": direct_sha,
        "formal_sha256": formal_sha,
        "pairs": rows,
        "formal_verified_differences": expansions,
        "formal_false_alarms": false_alarms,
        "adds_verified_value": adds_value,
        "decision": "expand" if expansions >= 2 and false_alarms == 0 and adds_value else "stop",
    }
    write(output, result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze_command = commands.add_parser("freeze")
    freeze_command.add_argument("spec", type=Path)
    freeze_command.add_argument("output", type=Path)
    seal_command = commands.add_parser("seal")
    seal_command.add_argument("packet", type=Path)
    seal_command.add_argument("arm", choices=("direct", "formal"))
    seal_command.add_argument("inbox", type=Path)
    seal_command.add_argument("output", type=Path)
    score_command = commands.add_parser("score")
    score_command.add_argument("packet", type=Path)
    for name in ("custody", "direct", "formal"):
        score_command.add_argument(name, type=Path)
        score_command.add_argument(f"{name}_sha")
    score_command.add_argument("output", type=Path)
    arguments = parser.parse_args()
    if arguments.command == "freeze":
        summary = freeze(arguments.spec, arguments.output)
    elif arguments.command == "seal":
        summary = {
            "receipt_sha256": seal(
                arguments.packet, arguments.arm, arguments.inbox, arguments.output
            )
        }
    else:
        summary = score(
            arguments.packet,
            arguments.custody,
            arguments.custody_sha,
            arguments.direct,
            arguments.direct_sha,
            arguments.formal,
            arguments.formal_sha,
            arguments.output,
        )
        summary = {
            key: summary[key]
            for key in (
                "decision",
                "formal_verified_differences",
                "formal_false_alarms",
                "adds_verified_value",
            )
        }
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
