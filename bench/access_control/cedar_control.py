"""Qualify a fictional document-sharing policy against the independent Cedar CLI."""

from __future__ import annotations

import argparse
import csv
import io
import json
import platform
import re
import subprocess
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from app.dsl.ast import BOOL, Claim, Expr, ExprOp, PolicyModule, Rule, SymbolDecl
from app.verifier.batch import verify_many
from app.verifier.models import Finding, VerificationResult

CEDAR_VERSION = "cedar-policy-cli 4.16.0"
RELEASE = "https://github.com/cedar-policy/cedar/releases/tag/cedar-policy-cli-v4.16.0"
REVISIONS = ("before", "after")
FEATURES = ("member", "owner", "restricted", "suspended", "edit", "approved")
SOLVER_TIMEOUT_MS = 2_000
CEDAR_TIMEOUT_SECONDS = 10
DECISION_CODES = {"ALLOW": 0, "DENY": 2}
BENIGN_NOTES = {
    "note: this decision was due to the following policies:",
    "note: no policies applied to this request",
}

BEFORE = """\
permit(principal is User, action == Action::"read", resource is Document)
when { principal.member };

permit(principal is User, action == Action::"edit", resource is Document)
when { resource.owner == principal };

forbid(principal is User, action, resource is Document)
when { principal.suspended };
"""
AFTER = (
    BEFORE
    + """
forbid(principal is User, action, resource is Document)
when { resource.restricted }
unless { context.approved };
"""
)

type Profile = tuple[bool, ...]


def record(attributes: dict) -> dict:
    return {"type": "Record", "attributes": attributes}


def schema() -> dict:
    boolean = {"type": "Boolean"}
    user = {"memberOfTypes": [], "shape": record({"member": boolean, "suspended": boolean})}
    document = {
        "memberOfTypes": [],
        "shape": record({"owner": {"type": "Entity", "name": "User"}, "restricted": boolean}),
    }
    return {
        "": {
            "entityTypes": {"User": user, "Document": document},
            "actions": {
                action: {
                    "appliesTo": {
                        "principalTypes": ["User"],
                        "resourceTypes": ["Document"],
                        "context": record({"approved": boolean}),
                    },
                }
                for action in ("read", "edit")
            },
        },
    }


def cedar_input(profile: Profile) -> tuple[dict, list[dict]]:
    member, owner, restricted, suspended, edit, approved = profile
    principal = {"type": "User", "id": "requester"}
    other = {"type": "User", "id": "other"}
    document = {"type": "Document", "id": "synthetic"}
    action = "edit" if edit else "read"
    request = {
        "principal": 'User::"requester"',
        "action": f'Action::"{action}"',
        "resource": 'Document::"synthetic"',
        "context": {"approved": approved},
    }
    entities = [
        {"uid": principal, "attrs": {"member": member, "suspended": suspended}, "parents": []},
        {"uid": other, "attrs": {"member": False, "suspended": False}, "parents": []},
        {
            "uid": document,
            "attrs": {
                "owner": {"__entity": principal if owner else other},
                "restricted": restricted,
            },
            "parents": [],
        },
    ]
    return request, entities


def profile_id(profile: Profile) -> str:
    return "".join("1" if value else "0" for value in profile)


def oracle(raw: bytes, profiles: tuple[Profile, ...]) -> dict[Profile, tuple[bool, bool]]:
    rows = csv.reader(io.StringIO(raw.decode("utf-8")))
    header = [*FEATURES, "before_allow", "after_allow"]
    if next(rows, None) != header:
        raise ValueError("Cedar oracle does not have the registered columns")
    result = {}
    for row in rows:
        if len(row) != len(header) or any(value not in {"0", "1"} for value in row):
            raise ValueError("An oracle row must contain eight binary values")
        *inputs, before, after = (value == "1" for value in row)
        key = tuple(inputs)
        if key in result:
            raise ValueError("Duplicate request profile in Cedar oracle")
        result[key] = before, after
    if set(result) != set(profiles):
        raise ValueError("Cedar oracle does not cover all 64 distinct request profiles")
    return result


def policyproof_module(revision: str) -> PolicyModule:
    # Independent hand encoding of the fixture, without translating the Cedar syntax.
    member, owner, restricted, suspended, edit, approved = (Expr.ref(name) for name in FEATURES)
    grant = Expr(
        op=ExprOp.OR,
        args=(
            Expr(op=ExprOp.AND, args=(Expr(op=ExprOp.NOT, arg=edit), member)),
            Expr(op=ExprOp.AND, args=(edit, owner)),
        ),
    )
    conditions = [grant, Expr(op=ExprOp.NOT, arg=suspended)]
    if revision == "after":
        conditions.append(Expr(op=ExprOp.OR, args=(Expr(op=ExprOp.NOT, arg=restricted), approved)))
    return PolicyModule(
        module_id=f"cedar_c1_{revision}",
        declarations=tuple(
            SymbolDecl(symbol_id=name, name=name, description=name, sort=BOOL)
            for name in (*FEATURES, "allowed")
        ),
        rules=(
            Rule(
                rule_id=f"define_access_{revision}",
                name="Permission for a fully specified synthetic request",
                assertion=Expr(
                    op=ExprOp.EQ,
                    left=Expr.ref("allowed"),
                    right=Expr(op=ExprOp.AND, args=tuple(conditions)),
                ),
            ),
        ),
    )


def claim_for(profile: Profile) -> Claim:
    return Claim(
        claim_id=f"request_{profile_id(profile)}",
        premise=Expr(
            op=ExprOp.AND,
            args=tuple(
                Expr(op=ExprOp.EQ, left=Expr.ref(name), right=Expr.boolean(value))
                for name, value in zip(FEATURES, profile, strict=True)
            ),
        ),
        conclusion=Expr.ref("allowed"),
        source_text=f"The complete synthetic request {profile_id(profile)} is allowed.",
    )


def verified_decision(result: VerificationResult) -> bool | None:
    if result.independently_validated:
        return {Finding.VALID: True, Finding.INVALID: False}.get(result.finding)
    return None


def encode(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def native(binary: Path, args: list[str], cwd: Path) -> dict:
    try:
        process = subprocess.run(
            [binary, *args],
            cwd=cwd,
            capture_output=True,
            timeout=CEDAR_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        return {
            "args": args,
            "returncode": None,
            "status": "timeout",
            "stdout": (error.stdout or b"").decode(errors="replace"),
            "stderr": (error.stderr or b"").decode(errors="replace"),
        }
    except OSError as error:
        return {
            "args": args,
            "returncode": None,
            "status": "runtime_error",
            "stdout": "",
            "stderr": str(error),
        }
    return {
        "args": args,
        "returncode": process.returncode,
        "status": "exited",
        "stdout": process.stdout.decode(errors="replace"),
        "stderr": process.stderr.decode(errors="replace"),
    }


def validate(binary: Path, policy: str, cwd: Path) -> dict:
    result = native(
        binary,
        [
            "validate",
            "--schema",
            "schema.json",
            "--schema-format",
            "json",
            "--deny-warnings",
            "--policies",
            policy,
            "--error-format",
            "json",
        ],
        cwd,
    )
    try:
        report = json.loads(result["stdout"])
    except ValueError:
        report = None
    result["validated"] = (
        result["returncode"] == 0
        and not result["stderr"].strip()
        and isinstance(report, dict)
        and report.get("message") == "policy set validation passed"
        and report.get("severity") == "advice"
    )
    return result


def authorize(binary: Path, directory: str, policy: str, cwd: Path) -> dict:
    result = native(
        binary,
        [
            "authorize",
            "--schema",
            "schema.json",
            "--schema-format",
            "json",
            "--request-validation",
            "true",
            "--policies",
            policy,
            "--request-json",
            f"{directory}/request.json",
            "--entities",
            f"{directory}/entities.json",
            "--error-format",
            "json",
            "--verbose",
        ],
        cwd,
    )
    lines = [line.strip() for line in result["stdout"].splitlines() if line.strip()]
    decisions = [line for line in lines if line in DECISION_CODES]
    raw = decisions[0] if len(decisions) == 1 else None
    result.update({"cedar_reported_decision": raw, "decision": None})
    if result["status"] != "exited":
        return result
    # The native CLI can report DENY and a policy evaluation error on stdout.
    diagnostic = result["stderr"].strip() or any(
        line not in DECISION_CODES
        and line not in BENIGN_NOTES
        and not re.fullmatch(r"policy[0-9]+", line)
        for line in lines
    )
    if diagnostic:
        result["status"] = "evaluation_error" if raw else "input_or_policy_error"
    elif raw in DECISION_CODES and result["returncode"] == DECISION_CODES[raw]:
        result.update({"status": "decided", "decision": raw == "ALLOW"})
    else:
        result["status"] = "unexpected_output"
    return result


def save_input(cwd: Path, relative: str, request: dict, entities: list[dict]) -> None:
    directory = cwd / relative
    directory.mkdir(parents=True)
    (directory / "request.json").write_bytes(encode(request))
    (directory / "entities.json").write_bytes(encode(entities))


def error_controls(binary: Path, cwd: Path) -> dict:
    complete = (True, True, True, False, False, True)
    cases = {}
    diagnostics = {
        "missing_context": "approved",
        "invalid_entity": "member",
        "unavailable_principal": "does not exist",
    }
    for name, marker in diagnostics.items():
        request, entities = cedar_input(complete)
        if name == "missing_context":
            request["context"].pop("approved")
        elif name == "invalid_entity":
            entities[0]["attrs"]["member"] = "yes"
        else:
            request["principal"] = 'User::"absent"'
        directory = f"controls/{name}"
        save_input(cwd, directory, request, entities)
        received = authorize(binary, directory, "after.cedar", cwd)
        expected = (
            "evaluation_error" if name == "unavailable_principal" else "input_or_policy_error"
        )
        cases[name] = received | {
            "expected_status": expected,
            "passed": received["decision"] is None
            and received["status"] == expected
            and marker in received["stdout"],
        }

    invalid = "controls/invalid-policy.cedar"
    (cwd / invalid).write_text(
        "permit(principal is User, action, resource is Document) when { principal.undeclared };\n",
        encoding="utf-8",
    )
    validation = validate(binary, invalid, cwd)
    cases["invalid_policy"] = validation | {
        "passed": validation["status"] == "exited"
        and validation["returncode"] == 3
        and not validation["validated"]
        and "undeclared" in validation["stdout"],
    }
    return cases


def changes(rows: list[dict], arm: str) -> dict:
    decisions = {
        revision: [row["revisions"][revision][arm] for row in rows] for revision in REVISIONS
    }
    if any(value is None for values in decisions.values() for value in values):
        return {
            "complete": False,
            "before_allowed": None,
            "after_allowed": None,
            "withdrawn": None,
            "added": None,
        }
    pairs = tuple(zip(decisions["before"], decisions["after"], strict=True))
    return {
        "complete": True,
        "before_allowed": sum(decisions["before"]),
        "after_allowed": sum(decisions["after"]),
        "withdrawn": [
            row["profile_id"]
            for row, pair in zip(rows, pairs, strict=True)
            if pair == (True, False)
        ],
        "added": [
            row["profile_id"]
            for row, pair in zip(rows, pairs, strict=True)
            if pair == (False, True)
        ],
    }


def evaluate(cedar: Path, stage: Path, profiles: tuple[Profile, ...], expected: dict) -> dict:
    claims = tuple(map(claim_for, profiles))
    models = {revision: policyproof_module(revision) for revision in REVISIONS}
    typed = {
        revision: verify_many(model, claims, timeout_ms=SOLVER_TIMEOUT_MS)
        for revision, model in models.items()
    }
    validations = {revision: validate(cedar, f"{revision}.cedar", stage) for revision in REVISIONS}
    rows = []
    for index, profile in enumerate(profiles):
        key = profile_id(profile)
        request, entities = cedar_input(profile)
        relative = f"requests/{key}"
        save_input(stage, relative, request, entities)
        versions = {}
        for revision, target in zip(REVISIONS, expected[profile], strict=True):
            engine = (
                authorize(cedar, relative, f"{revision}.cedar", stage)
                if validations[revision]["validated"]
                else {"status": "blocked_policy_validation", "decision": None}
            )
            proof = typed[revision][index]
            versions[revision] = {
                "expected": target,
                "cedar": engine["decision"],
                "policyproof": verified_decision(proof),
                "cedar_result": engine,
                "policyproof_result": proof.model_dump(mode="json"),
            }
        rows.append(
            {
                "profile_id": key,
                "facts": dict(zip(FEATURES, profile, strict=True)),
                "revisions": versions,
            }
        )
    controls = error_controls(cedar, stage)
    decisions = [row["revisions"][revision] for row in rows for revision in REVISIONS]
    summary = {
        "profiles": len(profiles),
        "planned_decisions": len(decisions),
        "cedar_matches_oracle": sum(row["cedar"] is row["expected"] for row in decisions),
        "policyproof_matches_oracle": sum(
            row["policyproof"] is row["expected"] for row in decisions
        ),
        "decisions_agree": sum(
            row["cedar"] is not None and row["cedar"] is row["policyproof"] for row in decisions
        ),
        "cedar_statuses": dict(Counter(row["cedar_result"]["status"] for row in decisions)),
        "policyproof_findings": dict(
            Counter(row["policyproof_result"]["finding"] for row in decisions)
        ),
        "differences": {arm: changes(rows, arm) for arm in ("expected", "cedar", "policyproof")},
        "error_controls": len(controls),
        "error_controls_passed": sum(control["passed"] for control in controls.values()),
    }
    diff = summary["differences"]["cedar"]
    summary["qualified"] = (
        summary["cedar_matches_oracle"]
        == summary["policyproof_matches_oracle"]
        == summary["decisions_agree"]
        == 128
        and diff["before_allowed"] == 16
        and diff["after_allowed"] == 12
        and len(diff["withdrawn"]) == 4
        and not diff["added"]
        and summary["error_controls_passed"] == len(controls)
    )
    for filename, value in {
        "validation.json": validations,
        "error-controls.json": controls,
        "decisions.json": rows,
        "policies.json": {name: model.model_dump(mode="json") for name, model in models.items()},
        "claims.json": [claim.model_dump(mode="json") for claim in claims],
        "summary.json": summary,
    }.items():
        (stage / filename).write_bytes(encode(value))
    return summary


def run(cedar: Path, reference: Path, output: Path) -> dict:
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Use a fresh Cedar control output directory: {output}")
    profiles = tuple(product((False, True), repeat=len(FEATURES)))
    raw_oracle = reference.read_bytes()
    expected = oracle(raw_oracle, profiles)
    cedar = cedar.resolve(strict=True)
    output = output.absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".cedar-control-") as temporary:
        stage = Path(temporary) / "run"
        stage.mkdir(mode=0o700)
        identity = native(cedar, ["--version"], stage)
        if identity["returncode"] != 0 or identity["stdout"].strip() != CEDAR_VERSION:
            raise ValueError(f"Expected {CEDAR_VERSION}, observed {identity}")
        (stage / "schema.json").write_bytes(encode(schema()))
        (stage / "before.cedar").write_text(BEFORE, encoding="utf-8")
        (stage / "after.cedar").write_text(AFTER, encoding="utf-8")
        (stage / "request-oracle.csv").write_bytes(raw_oracle)
        summary = evaluate(cedar, stage, profiles, expected)
        manifest = {
            "protocol": "policyproof-cedar-c1-v1",
            "python": platform.python_version(),
            "policyproof": version("policyproof"),
            "z3": version("z3-solver"),
            "cedar_version": identity["stdout"].strip(),
            "cedar_release": RELEASE,
            "cedar_executable_sha256": sha256(cedar.read_bytes()).hexdigest(),
            "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
            "dimensions": FEATURES,
            "solver_timeout_ms": SOLVER_TIMEOUT_MS,
            "cedar_timeout_seconds": CEDAR_TIMEOUT_SECONDS,
            "files_sha256": {
                str(path.relative_to(stage)): sha256(path.read_bytes()).hexdigest()
                for path in sorted(stage.rglob("*"))
                if path.is_file()
            },
        }
        (stage / "manifest.json").write_bytes(encode(manifest))
        stage.rename(output)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cedar", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.cedar, args.reference, args.output)
    print(json.dumps(result, sort_keys=True))
    if not result["qualified"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
