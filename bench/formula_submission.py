"""Bound native first-write authoring with one mechanical correction.

The operator supplies the sealed request and worker metadata. Preflight uses
the native model and static sorts only. It never consults the solver or labels.
"""

from __future__ import annotations

import fcntl
from collections import Counter
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.dsl.ast import BOOL, Expr, ExprOp, Sort, SymbolDecl
from app.dsl.typecheck import TypeEnvironment, infer_sort
from app.translation.formula_models import Citation, FormulaReply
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


def operation(op: str, *operands: Expr) -> Expr:
    """Construct the native operand fields for a supported operation."""
    code = ExprOp(op)
    if code in _VARIADIC:
        return Expr(op=code, args=operands)
    if code == ExprOp.NOT and len(operands) == 1:
        return Expr(op=code, arg=operands[0])
    if code == ExprOp.IMPLIES and len(operands) == 2:
        return Expr(op=code, antecedent=operands[0], consequent=operands[1])
    if code in _BINARY and len(operands) == 2:
        return Expr(op=code, left=operands[0], right=operands[1])
    raise ValueError(f"Unsupported operation or operand count: {op} with {len(operands)}")


@dataclass
class PreflightResult:
    issues: list[str]
    undeclared_symbols: list[str]
    schema_valid: bool


def check_formula(response: Mapping[str, Any], public: Mapping[str, str]) -> PreflightResult:
    """Report native schema, reference, sort and citation errors without a solver."""
    try:
        reply = FormulaReply.model_validate(response)
    except ValueError as error:
        return PreflightResult([str(error)], [], False)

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
    for name, term in (
        ("premise", reply.premise),
        ("query", reply.query),
        *((f"rule {r.rule_id}", r.assertion) for r in reply.rules),
    ):
        undeclared.update(refs(term.model_dump(mode="json")) - symbols.keys())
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
    return PreflightResult(issues, sorted(undeclared), True)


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
