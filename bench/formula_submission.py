"""Bound native first-write authoring with one mechanical correction.

The operator supplies the sealed request and worker metadata. Preflight uses
the native model and static sorts only. It never consults the solver or labels.
"""

from __future__ import annotations

import fcntl
from collections import Counter
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from app.dsl.ast import BOOL, Expr, ExprOp, Sort, SymbolDecl
from app.dsl.typecheck import TypeEnvironment, infer_sort
from app.translation.formula_models import Citation, FormulaReply
from app.translation.route_compiler import signed
from app.translation.route_models import TargetIdentity
from app.translation.sat_diagnostics import refs
from pydantic_core import to_jsonable_python

from bench.fresh_grounded_campaign import _canonical, _no_symlinks, _read, _sha
from bench.initial_comparison import _put

PROTOCOL = "native-file-preflight-v1"
_SOURCES = frozenset(("policy_text", "scenario", "question"))
_VARIADIC = frozenset((ExprOp.AND, ExprOp.OR, ExprOp.ADD, ExprOp.MUL))
_BINARY = frozenset(
    (ExprOp.EQ, ExprOp.NE, ExprOp.LT, ExprOp.LE, ExprOp.GT, ExprOp.GE, ExprOp.SUB, ExprOp.DIV)
)


def operation(op: str, *operands: Expr, unless: Sequence[Expr] = ()) -> Expr:
    """Build a native expression, with alternative exceptions to an implication."""
    code = ExprOp(op)
    if unless and code != ExprOp.IMPLIES:
        raise ValueError("Exceptions can only qualify an implication")
    if code in _VARIADIC:
        return Expr(op=code, args=operands)
    if code == ExprOp.NOT and len(operands) == 1:
        return Expr(op=code, arg=operands[0])
    if code == ExprOp.IMPLIES and len(operands) == 2:
        antecedent, consequent = operands
        if unless:
            antecedent = operation(
                "and", antecedent, *(operation("not", exception) for exception in unless)
            )
        return Expr(op=code, antecedent=antecedent, consequent=consequent)
    if code in _BINARY and len(operands) == 2:
        return Expr(op=code, left=operands[0], right=operands[1])
    raise ValueError(f"Unsupported operation or operand count: {op} with {len(operands)}")


def procedure_assertion(
    condition: Expr, target: TargetIdentity, *, unless: Sequence[Expr] = ()
) -> Expr:
    """Compile a procedural instruction for its explicitly typed decision target."""
    if target.level not in {"application", "permission"}:
        raise ValueError("A procedure requires an application or permission target")
    return operation("implies", condition, Expr.ref(target.symbol_id), unless=unless)


def question_query(
    target: TargetIdentity, *, polarity: Literal["positive", "negative"], quote: str
) -> dict[str, Any]:
    """Build a single-target query and its citation using the question's polarity."""
    if polarity not in {"positive", "negative"}:
        raise ValueError("Question polarity must be positive or negative")
    return {"query": signed(target, polarity), "question_evidence": [quote]}


def scenario_premise(
    observations: Sequence[tuple[Expr, str]],
    *,
    reported_claims: Sequence[str] = (),
    uncertainties: Sequence[str] = (),
) -> dict[str, Any]:
    """Build native premise fields from cited observations and retain reported claims."""
    assertions = [assertion for assertion, _ in observations]
    if not assertions:
        premise = Expr.boolean(True)
    elif len(assertions) == 1:
        premise = assertions[0]
    else:
        premise = operation("and", *assertions)
    return {
        "premise": premise,
        "premise_evidence": [quote for _, quote in observations],
        "uncertainties": [
            *uncertainties,
            *(f"Reported claim: {quote}" for quote in reported_claims),
        ],
    }


@dataclass
class PreflightResult:
    issues: list[str]
    undeclared_symbols: list[str]
    schema_valid: bool
    query_has_references: bool
    query_only_symbols: list[str]


def check_formula(response: Mapping[str, Any], public: Mapping[str, str]) -> PreflightResult:
    """Report native schema, reference, sort and citation errors without a solver."""
    try:
        reply = FormulaReply.model_validate(response)
    except ValueError as error:
        return PreflightResult([str(error)], [], False, False, [])

    issues = []
    symbols = {}
    for declaration in reply.declarations:
        identifier = declaration.symbol_id
        if identifier in symbols:
            issues.append(f"Duplicate declaration: {identifier}")
        symbols[identifier] = SymbolDecl(
            symbol_id=identifier,
            name=identifier,
            description=declaration.description,
            sort=Sort.model_validate({"kind": declaration.sort}),
        )
    for identifier, count in Counter(rule.rule_id for rule in reply.rules).items():
        if count > 1:
            issues.append(f"Duplicate rule identity: {identifier}")
    undeclared = set(reply.outputs) - symbols.keys()
    for identifier in sorted(undeclared):
        issues.append(f"Undeclared output: {identifier}")

    environment = TypeEnvironment(symbols=symbols, enums={}, aliases={}, groups={})
    query_references = set()
    assertion_references = set()
    for name, term in (
        ("premise", reply.premise),
        ("query", reply.query),
        *((f"rule {r.rule_id}", r.assertion) for r in reply.rules),
    ):
        referenced = refs(term.model_dump(mode="json"))
        undeclared.update(referenced - symbols.keys())
        if name == "query":
            query_references = referenced
        else:
            assertion_references.update(referenced)
        try:
            if infer_sort(term, environment) != BOOL:
                issues.append(f"{name}: Boolean expression required")
        except ValueError as error:
            issues.append(f"{name}: {error}")

    for name, citations, source in (
        ("premise_evidence", reply.premise_evidence, "scenario"),
        ("question_evidence", reply.question_evidence, "question"),
        *((f"rule {r.rule_id}", r.evidence, "policy_text") for r in reply.rules),
    ):
        for index, citation in enumerate(citations):
            try:
                citation.check(public[source])
            except ValueError as error:
                issues.append(f"{name}[{index}]: {error}")
    query_only_symbols = sorted((query_references & symbols.keys()) - assertion_references)
    return PreflightResult(
        issues, sorted(undeclared), True, bool(query_references), query_only_symbols
    )


def preflight(response: Mapping[str, Any], public: Mapping[str, str]) -> list[str]:
    """Return the diagnostics used by the file submission protocol."""
    return check_formula(response, public).issues


@contextmanager
def submission_lock(job: Path):
    lock = job / ".submission.lock"
    _no_symlinks(lock)
    with lock.open("a+b") as handler:
        fcntl.flock(handler, fcntl.LOCK_EX)
        yield


class Submission:
    """Submit within one worker turn and retain every materialized draft."""

    def __init__(self, job: Path) -> None:
        self.job = Path(job).absolute()
        for name in ("request.json", "submission.json"):
            _no_symlinks(self.job / name)
        request = _read(self.job / "request.json")
        digest = request["request_sha256"]
        body = {key: value for key, value in request.items() if key != "request_sha256"}
        if request["protocol"] != "solver-first-v1" or _sha(_canonical(body)) != digest:
            raise ValueError("Native request hash or protocol does not match")
        metadata = _read(self.job / "submission.json")
        if set(metadata) != {"provider", "model", "settings", "request_sha256"}:
            raise ValueError("Expected operator-supplied native submission metadata")
        if any(not isinstance(value, str) or not value.strip() for value in metadata.values()):
            raise ValueError("Native submission metadata must contain nonempty strings")
        if metadata["request_sha256"] != digest:
            raise ValueError("Native submission metadata does not match this request")
        self.public = {name: request["payload"][name] for name in _SOURCES}
        self.metadata = metadata

    def evidence(self, source: str, quote: str) -> list[dict[str, Any]]:
        """Bind an exact literal span, or return an empty citation list."""
        text = self.public[source]
        start = text.find(quote) if quote else -1
        if start < 0:
            return []
        span = Citation(start=start, end=start + len(quote), quote=quote)
        return [span.model_dump(mode="json")]

    def submit(self, response: Mapping[str, Any] | FormulaReply) -> dict[str, Any]:
        """Publish a clean first draft, or allow one local mechanical correction."""
        if isinstance(response, FormulaReply):
            response = response.model_dump(mode="json")
        raw = _canonical(self.metadata | {"response": to_jsonable_python(dict(response))})
        target = self.job / "response.json"
        with submission_lock(self.job):
            _no_symlinks(target)
            if target.exists():
                raise ValueError("The native response has already been published")
            first = self.job / "draft-1.json"
            _no_symlinks(first)
            number = 2 if first.exists() else 1
            draft = self.job / f"draft-{number}.json"
            if draft.exists():
                raise ValueError("The mechanical correction has already been recorded")
            _put(draft, raw)
            issues = preflight(_read(draft)["response"], self.public)
            published = not issues or number == 2
            if published:
                _put(target, raw)
            result = {
                "draft": number,
                "sha256": _sha(raw),
                "mechanical_issues": issues,
                "published": published,
            }
            _put(self.job / f"draft-{number}-check.json", _canonical(result))
            return result

    def seal_last_draft(self) -> Path | None:
        """Close a terminal worker's last materialized draft unchanged."""
        with submission_lock(self.job):
            target = self.job / "response.json"
            first, second = (self.job / f"draft-{number}.json" for number in (1, 2))
            for path in (target, first, second):
                _no_symlinks(path)
            if second.exists() and not first.is_file():
                raise ValueError("The correction has no recorded first draft")
            draft = second if second.is_file() else first
            if not draft.is_file():
                if target.exists():
                    raise ValueError("The native response has no recorded draft")
                return None
            raw = draft.read_bytes()
            envelope = _read(draft)
            if (
                set(envelope) != {*self.metadata, "response"}
                or any(envelope[key] != value for key, value in self.metadata.items())
                or not isinstance(envelope["response"], dict)
            ):
                raise ValueError("Draft metadata differs from the assigned native job")
            _put(target, raw)
            return target
