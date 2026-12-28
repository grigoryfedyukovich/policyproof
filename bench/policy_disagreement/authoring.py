"""Construct typed policies from quoted rule fragments and retain bounded repairs."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Annotated, Literal

from app.compiler.z3_compiler import compile_policy
from app.dsl.ast import (
    BOOL,
    Declaration,
    EnumDecl,
    Expr,
    ExprOp,
    FrozenModel,
    PolicyModule,
    Rule,
    Sort,
    SourceRef,
    SymbolDecl,
    UnsupportedFragment,
)
from app.dsl.typecheck import TypeEnvironment, infer_sort
from pydantic import Field
from z3 import Z3Exception

IDENTIFIER = r"^[a-zA-Z_][a-zA-Z0-9_]*$"
type Name = Annotated[str, Field(pattern=IDENTIFIER, max_length=120)]
MAX_REPLY_BYTES = 256_000
PARAGRAPH_DELIMITER = re.compile(r"(?:\r?\n)[ \t]*(?:\r?\n)+")
FENCED = re.compile(r"\s*```(?:json)?[ \t]*\r?\n(.*?)\r?\n```\s*", re.S | re.I)


def unique_object(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate JSON fields")
    return result


def invalid_constant(value):
    raise ValueError(f"non-JSON constant: {value}")


DECODER = json.JSONDecoder(object_pairs_hook=unique_object, parse_constant=invalid_constant)


@dataclass(frozen=True)
class Clause:
    document: str
    start: int
    end: int
    text: str


def clauses_for(sources: dict[str, str]) -> dict[str, Clause]:
    clauses = {}
    for document, text in sorted(sources.items()):
        origin = 0
        segments = []
        for delimiter in PARAGRAPH_DELIMITER.finditer(text):
            segments.append((origin, delimiter.start()))
            origin = delimiter.end()
        segments.append((origin, len(text)))
        for ordinal, (start, end) in enumerate(segments, 1):
            content = text[start:end]
            if content.strip():
                clauses[f"{document}:p{ordinal:04d}"] = Clause(document, start, end, content)
    return clauses


class Citation(FrozenModel):
    clause_id: str = Field(min_length=1)
    excerpt: str = Field(min_length=1, max_length=12_000)


def resolve(citation: Citation, clauses: dict[str, Clause], sources: dict[str, str]) -> SourceRef:
    clause = clauses.get(citation.clause_id)
    if clause is None:
        raise ValueError(f"unknown clause {citation.clause_id!r}")
    if not citation.excerpt.strip():
        raise ValueError("a citation excerpt needs literal text")
    start = clause.text.find(citation.excerpt)
    if start < 0:
        raise ValueError(f"verbatim excerpt absent from {citation.clause_id}")
    if clause.text.find(citation.excerpt, start + 1) >= 0:
        raise ValueError(f"excerpt ambiguous within {citation.clause_id}; cite a longer excerpt")
    start += clause.start
    end = start + len(citation.excerpt)
    if end > clause.end or sources[clause.document][start:end] != citation.excerpt:
        raise ValueError("citation failed source round trip")
    return SourceRef(span_id=clause.document, start=start, end=end)


class SymbolFragment(FrozenModel):
    kind: Literal["symbol"]
    id: Name
    description: str = Field(min_length=1)
    sort: Sort

    def construct(self) -> SymbolDecl:
        return SymbolDecl(
            symbol_id=self.id, name=self.id, description=self.description, sort=self.sort
        )


class EnumFragment(FrozenModel):
    kind: Literal["enum"]
    id: Name
    members: tuple[str, ...] = Field(min_length=1)

    def construct(self) -> EnumDecl:
        return EnumDecl(enum_id=self.id, name=self.id, members=self.members)


type DeclarationFragment = Annotated[SymbolFragment | EnumFragment, Field(discriminator="kind")]


class RuleFragment(FrozenModel):
    name: str = Field(min_length=1)
    assertion: Expr
    guard: Expr = Field(default_factory=lambda: Expr.boolean(True))
    exceptions: tuple[Expr, ...] = ()
    citations: tuple[Citation, ...] = Field(min_length=1)


class DecisionFragment(FrozenModel):
    target: Name
    expression: Expr
    citations: tuple[Citation, ...] = Field(min_length=1)


class Omission(FrozenModel):
    text: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    citations: tuple[Citation, ...] = Field(min_length=1)


class PolicyDraft(FrozenModel):
    declarations: tuple[DeclarationFragment, ...] = ()
    rules: tuple[RuleFragment, ...] = ()
    decision: DecisionFragment | None = None
    unsupported: tuple[Omission, ...] = ()


class Submission(FrozenModel):
    author: str = Field(min_length=1)
    packet_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: Literal["translated", "abstain"]
    reason: str = ""
    fragment: PolicyDraft | None = None


@dataclass(frozen=True)
class Contract:
    module_id: str
    sources: dict[str, str]
    inputs: tuple[Declaration, ...] = ()
    output: str | None = None
    output_description: str = ""

    def packet(self) -> dict:
        return {
            "module_id": self.module_id,
            "clauses": {
                id: {"statute": clause.document, "text": clause.text}
                for id, clause in clauses_for(self.sources).items()
            },
            "inputs": [decl.model_dump(mode="json") for decl in self.inputs],
            "output": (
                {"id": self.output, "sort": "Bool", "definition": self.output_description}
                if self.output
                else None
            ),
            "response_schema": Submission.model_json_schema(),
            "instructions": (
                "Use only the supplied source clauses and PolicyProof typed expression schema. "
                "Return one JSON object. For each citation provide a clause_id and an exact, "
                "uniquely occurring excerpt from that clause. The host supplies all module and rule "
                "identifiers, source offsets, and typed objects. If the packet provides a named "
                "Boolean output, submit just its decision expression over the declared inputs. "
                "Otherwise propose explicit reusable declarations and rules for the primary statute. "
                "Declare unsupported source fragments with their citations. Abstain with a reason "
                "if you cannot translate the intended target."
            ),
        }

    def construct(self, draft: PolicyDraft, author: str) -> PolicyModule:
        clauses = clauses_for(self.sources)

        def provenance(items):
            return tuple(resolve(citation, clauses, self.sources) for citation in items)

        declarations = self.inputs or tuple(fragment.construct() for fragment in draft.declarations)
        if self.inputs and draft.declarations:
            raise ValueError("the packet already fixes the input inventory")
        if self.output is not None:
            if draft.decision is None or draft.decision.target != self.output or draft.rules:
                raise ValueError(
                    f"submit a single decision for declared Boolean target {self.output}"
                )
            env = TypeEnvironment.from_module(
                PolicyModule(module_id=self.module_id, declarations=declarations, rules=())
            )
            if infer_sort(draft.decision.expression, env) != BOOL:
                raise ValueError(f"decision for {self.output} must return Bool")
            declarations += (
                SymbolDecl(
                    symbol_id=self.output,
                    name=self.output,
                    sort=BOOL,
                    description=self.output_description,
                ),
            )
            rules = (
                Rule(
                    rule_id="rule_001",
                    name=self.output_description,
                    assertion=Expr(
                        op=ExprOp.EQ, left=Expr.ref(self.output), right=draft.decision.expression
                    ),
                    provenance=provenance(draft.decision.citations),
                    author=author,
                ),
            )
        else:
            if not draft.rules or draft.decision is not None:
                raise ValueError("submit reusable rule fragments for a policy library")
            rules = tuple(
                Rule(
                    rule_id=f"rule_{index:03d}",
                    name=fragment.name,
                    assertion=fragment.assertion,
                    guard=fragment.guard,
                    exceptions=fragment.exceptions,
                    provenance=provenance(fragment.citations),
                    author=author,
                )
                for index, fragment in enumerate(draft.rules, 1)
            )
        module = PolicyModule(
            module_id=self.module_id,
            source_document_ids=tuple(sorted(self.sources)),
            declarations=declarations,
            rules=rules,
            unsupported_fragments=tuple(
                UnsupportedFragment(
                    text=omit.text, reason=omit.reason, provenance=provenance(omit.citations)
                )
                for omit in draft.unsupported
            ),
        )
        compile_policy(module)
        return module


def parse_json(raw: bytes) -> dict:
    if len(raw) > MAX_REPLY_BYTES:
        raise ValueError("submission exceeds byte limit")
    value = DECODER.decode(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("expected one JSON object")
    return value


def _trailing_commas(text: str) -> list[int]:
    quoted = escaped = False
    found = []
    for index, char in enumerate(text):
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char == ",":
            suffix = text[index + 1 :].lstrip()
            if suffix and suffix[0] in "]}":
                found.append(index)
    return found


def recover_json(raw: bytes) -> tuple[bytes, str | None]:
    """Allow one formatting-only correction, never rewrite a complete field."""
    try:
        parse_json(raw)
        return raw, None
    except json.JSONDecodeError as original:
        text = raw.decode("utf-8")
        if match := FENCED.fullmatch(text):
            candidate, edit = match[1].encode(), "single_json_code_fence"
        else:
            offsets = _trailing_commas(text)
            if len(offsets) == 1:
                offset = offsets[0]
                candidate, edit = (
                    (text[:offset] + text[offset + 1 :]).encode(),
                    "single_trailing_comma",
                )
            else:
                stripped = text.lstrip()
                try:
                    first, end = DECODER.raw_decode(stripped)
                except json.JSONDecodeError:
                    raise original from None
                if not isinstance(first, dict) or stripped[end:].strip() != "}":
                    raise original from None
                candidate, edit = stripped[:end].encode(), "single_extra_object_close"
        parse_json(candidate)
        return candidate, edit


def input_evidence(raw: bytes) -> dict:
    return {"sha256": sha256(raw).hexdigest(), "raw_b64": base64.b64encode(raw).decode()}


def admit(contract: Contract, raw: bytes, packet_sha256: str, author: str) -> dict:
    record = {"original": input_evidence(raw), "status": "invalid"}
    try:
        candidate, repair = recover_json(raw)
        if repair:
            record["syntax_repair"] = {"operation": repair, **input_evidence(candidate)}
        payload = Submission.model_validate(parse_json(candidate))
        if (payload.packet_sha256, payload.author) != (packet_sha256, author):
            raise ValueError("submission must bind to the issued packet and author")
        if payload.status == "abstain" and payload.fragment is None and payload.reason.strip():
            return record | {"status": "abstain", "reason": payload.reason}
        if payload.status != "translated" or payload.fragment is None:
            raise ValueError("expected a translated fragment or an explained abstention")
        module = contract.construct(payload.fragment, author)
        return record | {"status": "accepted", "module": module.model_dump(mode="json")}
    except (ValueError, ArithmeticError, RecursionError, Z3Exception) as error:
        return record | {"error": str(error)}


def correction_packet(original_packet: dict, result: dict) -> dict:
    """Offer one feedback turn for a structurally invalid first author response."""
    if result["status"] != "invalid" or "correction" in result:
        raise ValueError("one correction is allowed for an invalid first attempt")
    first = result["original"]
    raw_text = base64.b64decode(first["raw_b64"]).decode("utf-8", errors="replace")
    return {
        **original_packet,
        "correction": {
            "first_response_sha256": first["sha256"],
            "response": raw_text,
            "validation_error": result["error"],
            "attempt": 1,
        },
        "instructions": original_packet["instructions"]
        + (
            " Correct the specified validation error once. Keep the policy scope and meaning "
            "of all other rules. The host will retain both responses."
        ),
    }


def retain_correction(first: dict, second: dict) -> dict:
    if first["status"] != "invalid" or "correction" in first or "correction" in second:
        raise ValueError("expected one invalid original and one separate correction")
    return first | {"correction": second, "final_status": second["status"]}
