"""Verify two Cedar policies over the 64-request C2 document-sharing domain."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from hashlib import sha256
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import z3

from app.compiler.evaluator import evaluate
from app.compiler.z3_compiler import Z3Context, compile_expr
from app.dsl.ast import BOOL, Expr, ExprOp, PolicyModule, SymbolDecl
from app.dsl.typecheck import (
    TypeEnvironment,
    infer_sort,
    validate_expression_complexity,
)

FIELDS = ("member", "owner", "restricted", "suspended", "edit", "approved")
SCHEMA = """\
entity User { member: Bool, suspended: Bool };
entity Document { owner: User, restricted: Bool };
action "read", "edit" appliesTo {
    principal: User, resource: Document, context: { approved: Bool }
};
"""
CEDAR_VERSION = "cedar-policy-cli 4.16.0"
_BOOLEAN_OPS = frozenset({ExprOp.BOOL, ExprOp.REF, ExprOp.NOT, ExprOp.AND, ExprOp.OR})
_SOLVER_TIMEOUT_MS = 5_000
_CEDAR_TIMEOUT_SECONDS = 30

type Profile = tuple[bool, ...]
type Classification = Literal["equivalent", "tightening", "relaxation", "mixed"]


class CedarComparisonError(RuntimeError):
    """A policy, native decision, or solver result could not be verified."""


@dataclass(frozen=True)
class CedarRevision:
    """Cedar policy bytes and the reviewed Boolean formula for its allow decision."""

    cedar: bytes
    allow: Expr


@dataclass(frozen=True)
class CedarComparison:
    """Complete directional results for the displayed request domain."""

    classification: Classification
    bit_order: tuple[str, ...]
    profiles: int
    decisions_checked: int
    before_allowed: tuple[str, ...]
    after_allowed: tuple[str, ...]
    withdrawn: tuple[str, ...]
    added: tuple[str, ...]
    witnesses: dict[str, tuple[bool, bool]]
    cedar_version: str
    z3_version: str
    sha256: dict[str, str]
    protocol: str = "policyproof-cedar-c2-v1"


def _check_formula(expr: Expr, revision: str, env: TypeEnvironment) -> None:
    pending = [expr]
    while pending:
        node = pending.pop()
        if node.op not in _BOOLEAN_OPS:
            raise ValueError(f"{revision} formula uses unsupported operator {node.op}")
        if node.arg is not None:
            pending.append(node.arg)
        pending.extend(node.args)
    try:
        infer_sort(expr, env)
        validate_expression_complexity(expr, env)
    except ValueError as error:
        raise ValueError(f"{revision} formula: {error}") from error


def _profile_id(profile: Profile) -> str:
    return "".join("1" if bit else "0" for bit in profile)


def _enumerate(
    condition: z3.BoolRef, variables: tuple[z3.BoolRef, ...], direction: str
) -> tuple[str, ...]:
    solver = z3.Solver()
    solver.set(timeout=_SOLVER_TIMEOUT_MS)
    solver.add(condition)
    found: set[str] = set()
    while True:
        status = solver.check()
        if status == z3.unsat:
            return tuple(sorted(found))
        if status != z3.sat:
            raise CedarComparisonError(f"{direction} search unresolved: {solver.reason_unknown()}")
        model = solver.model()
        values = tuple(model.eval(variable, model_completion=True) for variable in variables)
        row = _profile_id(tuple(z3.is_true(value) for value in values))
        if row in found:
            raise CedarComparisonError(f"{direction} search repeated profile {row}")
        found.add(row)
        solver.add(
            z3.Or([variable != value for variable, value in zip(variables, values, strict=True)])
        )


def _request(profile: Profile) -> tuple[dict[str, object], list[dict[str, object]]]:
    member, owner, restricted, suspended, edit, approved = profile
    requester = {"type": "User", "id": "alice"}
    other = {"type": "User", "id": "bob"}
    action = "edit" if edit else "read"
    request: dict[str, object] = {
        "principal": 'User::"alice"',
        "action": f'Action::"{action}"',
        "resource": 'Document::"doc"',
        "context": {"approved": approved},
    }
    entities: list[dict[str, object]] = [
        {"uid": requester, "attrs": {"member": member, "suspended": suspended}, "parents": []},
        {"uid": other, "attrs": {"member": False, "suspended": False}, "parents": []},
        {
            "uid": {"type": "Document", "id": "doc"},
            "attrs": {
                "owner": {"__entity": requester if owner else other},
                "restricted": restricted,
            },
            "parents": [],
        },
    ]
    return request, entities


def _native(binary: Path, *args: str | Path) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            [binary, *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=_CEDAR_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CedarComparisonError(f"Cedar {args[0]} failed: {error}") from error


def _diagnostic(result: subprocess.CompletedProcess[str]) -> str:
    return f"exit {result.returncode}, stdout {result.stdout.strip()!r}, stderr {result.stderr.strip()!r}"


class _Cedar:
    def __init__(self, binary: Path, work: Path, before: CedarRevision, after: CedarRevision):
        self.binary = binary
        self.schema = work / "schema.cedarschema"
        self.request = work / "request.json"
        self.entities = work / "entities.json"
        self.policies = {"before": work / "before.cedar", "after": work / "after.cedar"}
        self.schema.write_text(SCHEMA, encoding="utf-8")
        self.policies["before"].write_bytes(before.cedar)
        self.policies["after"].write_bytes(after.cedar)

    def validate(self, revision: str) -> None:
        result = _native(
            self.binary,
            "validate",
            "--schema",
            self.schema,
            "--policies",
            self.policies[revision],
            "--deny-warnings",
            "--error-format",
            "json",
        )
        try:
            report = json.loads(result.stdout)
        except ValueError:
            report = None
        if (
            result.returncode
            or result.stderr.strip()
            or not isinstance(report, dict)
            or report.get("message") != "policy set validation passed"
            or report.get("severity") != "advice"
        ):
            raise CedarComparisonError(f"Cedar {revision} validation failed: {_diagnostic(result)}")

    def decide(self, revision: str, profile: Profile) -> bool:
        request, entities = _request(profile)
        self.request.write_text(json.dumps(request), encoding="utf-8")
        self.entities.write_text(json.dumps(entities), encoding="utf-8")
        result = _native(
            self.binary,
            "authorize",
            "--schema",
            self.schema,
            "--policies",
            self.policies[revision],
            "--request-validation",
            "true",
            "--request-json",
            self.request,
            "--entities",
            self.entities,
            "--error-format",
            "plain",
        )
        outcome = (result.returncode, result.stdout.strip())
        if result.stderr.strip() or outcome not in {(0, "ALLOW"), (2, "DENY")}:
            raise CedarComparisonError(
                f"Cedar {revision} profile {_profile_id(profile)} unresolved: {_diagnostic(result)}"
            )
        return outcome == (0, "ALLOW")


def _classification(withdrawn: tuple[str, ...], added: tuple[str, ...]) -> Classification:
    if withdrawn and added:
        return "mixed"
    if withdrawn:
        return "tightening"
    if added:
        return "relaxation"
    return "equivalent"


def compare_cedar_revisions(
    before: CedarRevision, after: CedarRevision, *, cedar: Path
) -> CedarComparison:
    """Exhaust both differences and check all 128 decisions in Cedar 4.16.0."""
    versions = {"before": before, "after": after}
    env = TypeEnvironment.from_module(
        PolicyModule(
            module_id="cedar_c2_domain",
            declarations=tuple(
                SymbolDecl(symbol_id=field, name=field, sort=BOOL, description=field)
                for field in FIELDS
            ),
            rules=(),
        )
    )
    for name, revision in versions.items():
        _check_formula(revision.allow, name, env)

    binary = cedar.resolve(strict=True)
    native_version = _native(binary, "--version")
    if (
        native_version.returncode
        or native_version.stderr.strip()
        or native_version.stdout.strip() != CEDAR_VERSION
    ):
        raise CedarComparisonError(f"Expected {CEDAR_VERSION}: {_diagnostic(native_version)}")
    variables = tuple(z3.Bool(field) for field in FIELDS)
    context = Z3Context(symbols=dict(zip(FIELDS, variables, strict=True)), enums={})
    old, new = (compile_expr(revision.allow, context) for revision in versions.values())
    withdrawn = _enumerate(z3.And(old, z3.Not(new)), variables, "withdrawn")
    added = _enumerate(z3.And(new, z3.Not(old)), variables, "added")

    profiles = {_profile_id(row): row for row in product((False, True), repeat=len(FIELDS))}
    witnesses: dict[str, tuple[bool, bool]] = {}
    with TemporaryDirectory(prefix="policyproof-cedar-") as directory:
        native = _Cedar(binary, Path(directory), before, after)
        allowed: dict[str, set[str]] = {}
        for name, revision in versions.items():
            native.validate(name)
            allowed[name] = set()
            for profile_id, profile in profiles.items():
                decision = native.decide(name, profile)
                modeled = evaluate(revision.allow, dict(zip(FIELDS, profile, strict=True)))
                if modeled is not decision:
                    raise CedarComparisonError(
                        f"{name} profile {profile_id}: formula={modeled}, Cedar={decision}"
                    )
                if decision:
                    allowed[name].add(profile_id)

        if set(withdrawn) != allowed["before"] - allowed["after"]:
            raise CedarComparisonError("Withdrawn profiles differ between Z3 and Cedar")
        if set(added) != allowed["after"] - allowed["before"]:
            raise CedarComparisonError("Added profiles differ between Z3 and Cedar")
        for changed, expected in ((withdrawn, (True, False)), (added, (False, True))):
            for row in changed:
                replay = (
                    native.decide("before", profiles[row]),
                    native.decide("after", profiles[row]),
                )
                if replay != expected:
                    raise CedarComparisonError(f"Cedar witness replay failed for profile {row}")
                witnesses[row] = replay

    hashes = {
        "schema": sha256(SCHEMA.encode()).hexdigest(),
        "cedar_cli": sha256(binary.read_bytes()).hexdigest(),
    }
    for name, revision in versions.items():
        hashes[f"{name}_cedar"] = sha256(revision.cedar).hexdigest()
        formula = revision.allow.model_dump(mode="json", exclude_defaults=True)
        hashes[f"{name}_formula"] = sha256(
            json.dumps(formula, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    return CedarComparison(
        classification=_classification(withdrawn, added),
        bit_order=FIELDS,
        profiles=len(profiles),
        decisions_checked=len(versions) * len(profiles),
        before_allowed=tuple(sorted(allowed["before"])),
        after_allowed=tuple(sorted(allowed["after"])),
        withdrawn=withdrawn,
        added=added,
        witnesses=witnesses,
        cedar_version=CEDAR_VERSION,
        z3_version=z3.get_version_string(),
        sha256=hashes,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cedar", type=Path, required=True, help="Path to Cedar CLI 4.16.0")
    parser.add_argument("--before-policy", type=Path, required=True)
    parser.add_argument("--before-formula", type=Path, required=True)
    parser.add_argument("--after-policy", type=Path, required=True)
    parser.add_argument("--after-formula", type=Path, required=True)
    args = parser.parse_args(argv)

    def load(policy: Path, formula: Path) -> CedarRevision:
        try:
            return CedarRevision(
                policy.read_bytes(), Expr.model_validate_json(formula.read_bytes(), strict=True)
            )
        except (OSError, ValueError) as error:
            raise ValueError(f"{policy} / {formula}: {error}") from error

    try:
        comparison = compare_cedar_revisions(
            load(args.before_policy, args.before_formula),
            load(args.after_policy, args.after_formula),
            cedar=args.cedar,
        )
    except (OSError, ValueError) as error:
        print(f"Invalid Cedar comparison input: {error}", file=sys.stderr)
        return 2
    except (CedarComparisonError, z3.Z3Exception) as error:
        print(f"Cedar comparison unverified: {error}", file=sys.stderr)
        return 1
    print(json.dumps(asdict(comparison), sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
