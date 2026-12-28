"""Build typed decisions from bounded, acyclic fragments and retain compiler feedback."""

from __future__ import annotations

from typing import Annotated, Literal

from app.dsl.ast import BOOL, Expr, ExprOp, FrozenModel, PolicyModule
from app.dsl.typecheck import TypeEnvironment, infer_sort
from pydantic import Field, StrictBool, StrictInt
from z3 import Z3Exception

from .authoring import (
    Citation,
    Contract,
    DecisionFragment,
    PolicyDraft,
    correction_packet,
    input_evidence,
    parse_json,
    recover_json,
    retain_correction,
)

Index = Annotated[int, Field(strict=True, ge=0, lt=96)]
BINARY = {
    "eq": ExprOp.EQ,
    "ne": ExprOp.NE,
    "lt": ExprOp.LT,
    "le": ExprOp.LE,
    "gt": ExprOp.GT,
    "ge": ExprOp.GE,
}


class Step(FrozenModel):
    op: Literal["ref", "const", "not", "and", "or", "eq", "ne", "lt", "le", "gt", "ge", "branch"]
    inputs: tuple[Index, ...] = ()
    field: str | None = None
    value: StrictBool | StrictInt | None = None


class Program(FrozenModel):
    target: str
    steps: tuple[Step, ...] = Field(min_length=1, max_length=96)
    citations: tuple[Citation, ...] = Field(min_length=1)


class FragmentReply(FrozenModel):
    author: str = Field(min_length=1)
    packet_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: Literal["translated", "abstain"]
    program: Program | None = None
    reason: str = ""


def _construct(step, nodes, env):
    args = tuple(nodes[index] for index in step.inputs)
    if step.op == "ref":
        if args or not step.field or step.value is not None:
            raise ValueError("ref uses one declared field name")
        return Expr.ref(step.field)
    if step.op == "const":
        if args or step.field is not None or step.value is None:
            raise ValueError("const uses one Boolean or integer literal")
        if type(step.value) is bool:
            return Expr.boolean(step.value)
        return Expr.integer(step.value)
    if step.field is not None or step.value is not None:
        raise ValueError("operation accepts only inputs referring to earlier steps")
    if step.op in ("and", "or") and len(args) >= 2:
        return Expr(op=ExprOp.AND if step.op == "and" else ExprOp.OR, args=args)
    if step.op == "not" and len(args) == 1:
        return Expr(op=ExprOp.NOT, arg=args[0])
    if step.op in BINARY and len(args) == 2:
        return Expr(op=BINARY[step.op], left=args[0], right=args[1])
    if step.op == "branch" and len(args) == 3:
        condition, yes, no = args
        if any(infer_sort(arg, env) != BOOL for arg in args):
            raise ValueError("branch condition and both outcomes must be Boolean")
        return Expr(
            op=ExprOp.OR,
            args=(
                Expr(op=ExprOp.AND, args=(condition, yes)),
                Expr(op=ExprOp.AND, args=(Expr(op=ExprOp.NOT, arg=condition), no)),
            ),
        )
    raise ValueError("incorrect operand count for operation")


def construct(contract: Contract, program: Program, author: str):
    if contract.output is None or program.target != contract.output:
        raise ValueError(f"target must match the declared Boolean decision {contract.output}")
    env = TypeEnvironment.from_module(
        PolicyModule(module_id=contract.module_id, declarations=contract.inputs, rules=())
    )
    nodes = []
    for index, step in enumerate(program.steps):
        try:
            if any(child >= index for child in step.inputs):
                raise ValueError("input indices must point to earlier steps")
            expression = _construct(step, nodes, env)
            infer_sort(expression, env)
        except ValueError as error:
            raise ValueError(f"steps[{index}] {step.op}: {error}") from error
        nodes.append(expression)

    reached = set()
    pending = [len(nodes) - 1]
    while pending:
        child = pending.pop()
        if child not in reached:
            reached.add(child)
            pending.extend(program.steps[child].inputs)
    if len(reached) != len(nodes):
        raise ValueError("some steps are disconnected from the last step")
    draft = PolicyDraft(
        decision=DecisionFragment(
            target=program.target,
            expression=nodes[-1],
            citations=program.citations,
        )
    )
    return contract.construct(draft, author)


def make_packet(contract: Contract):
    if not contract.output:
        raise ValueError("the fragment packet needs one host-defined Boolean target")
    return contract.packet() | {
        "response_schema": FragmentReply.model_json_schema(),
        "instructions": (
            "Return one JSON object as specified. For translated status, construct the named Boolean target "
            "using the ordered program steps. Use ref with a declared field, or const with a Boolean or "
            "integer value. Every operation input is the zero-based index of an earlier step. Use and/or "
            "with at least two inputs, not with one, comparisons with two, and branch with condition, "
            "Boolean then-result, and Boolean else-result in that order. The last step is the full decision. "
            "Use every step and do not supply formulas as text. Cite literal source excerpts with clause_ids. "
            "The host validates the types, constructs the policy and sets citation offsets. Abstain with "
            "a reason if the source cannot be translated."
        ),
    }


def admit(contract: Contract, raw: bytes, packet_hash: str, author: str):
    result = {"status": "invalid", "original": input_evidence(raw)}
    try:
        candidate, syntax_repair = recover_json(raw)
        if syntax_repair:
            result["syntax_repair"] = {"operation": syntax_repair, **input_evidence(candidate)}
        reply = FragmentReply.model_validate(parse_json(candidate))
        if (reply.packet_sha256, reply.author) != (packet_hash, author):
            raise ValueError("submission does not bind to the issued packet and author")
        if reply.status == "abstain" and reply.program is None and reply.reason.strip():
            return result | {"status": "abstain", "reason": reply.reason}
        if reply.status != "translated" or reply.program is None:
            raise ValueError("expected a translated program or explained abstention")
        return result | {
            "status": "accepted",
            "module": construct(contract, reply.program, author).model_dump(mode="json"),
        }
    except (ValueError, ArithmeticError, RecursionError, Z3Exception) as error:
        return result | {"error": str(error)}


def admit_correction(
    contract: Contract, first: dict, packet: dict, new: bytes, packet_hash: str, author: str
):
    """Retain one independently bound correction as well as its first failure."""
    feedback = packet.get("correction")
    if feedback != correction_packet(make_packet(contract), first)["correction"]:
        raise ValueError("correction does not bind to the original diagnostic")
    return retain_correction(first, admit(contract, new, packet_hash, author))
