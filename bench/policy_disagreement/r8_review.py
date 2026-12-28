"""Bind forward review replacements to the host's declared Boolean output."""

from app.dsl.ast import FrozenModel
from pydantic import Field

from .authoring import Citation, parse_json, recover_json
from .r7_transfer import ReviewReply, contract, decode_review, review_packet
from .structured import Step
from .study import digest, stable


class Replacement(FrozenModel):
    steps: tuple[Step, ...] = Field(min_length=1, max_length=96)
    citations: tuple[Citation, ...] = Field(min_length=1)


class BoundReview(ReviewReply):
    program: Replacement | None = None


def packet(source, offer, arm):
    value = review_packet(source, offer, arm)
    value["question_text"] = value.pop("target")
    value["output"] = contract(source).packet()["output"]
    value["response_schema"] = BoundReview.model_json_schema()
    value["instructions"] = value["instructions"].replace(
        "Use the named allow decision for any repair.",
        "The host binds the output. A replacement program contains only steps and citations.",
    )
    return value


def decode(raw, job, source, offer, issued):
    if (
        digest(stable(issued)) != job["packet_sha256"]
        or issued["output"] != contract(source).packet()["output"]
    ):
        raise ValueError("review packet does not bind to the host's declared Boolean output")
    candidate, syntax = recover_json(raw)
    reply = BoundReview.model_validate(parse_json(candidate))
    if reply.program is not None:
        body = reply.model_dump(mode="json")
        body["program"]["target"] = issued["output"]["id"]
        candidate = stable(body)
    return decode_review(candidate, job, source, offer) | {"syntax_repair": syntax}
