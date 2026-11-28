"""Restrict acquisition ranking to exact, reviewed operations in pinned excerpts."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any, Literal

from bench import answer_specific_dated_rule_recovery as dated
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source
from bench import portfolio_acquisition_policy as policy
from bench import portfolio_evidence_acquisition as acquisition
from bench.roadmap_full_inputs import canonical, digest, read

Relation = Literal["governs", "related", "outside"]
CoverageState = Literal["governing_clause", "related_only", "no_applicable_entry", "review_needed"]


@dataclass(frozen=True)
class Operation:
    action: str
    object: str
    outcome: str

    def __post_init__(self) -> None:
        if any(
            not isinstance(value, str) or not value.strip() or not value.isprintable()
            for value in (self.action, self.object, self.outcome)
        ):
            raise ValueError("action, object and requested outcome must be explicit")


@dataclass(frozen=True)
class TargetReview:
    public_sha256: str
    operation: Operation
    question_quote: str
    scenario_quote: str | None = None

    def verify(self, public: dict[str, Any]) -> None:
        if self.public_sha256 != digest(canonical(public)):
            raise ValueError("target review does not bind the exact original case")
        if not self.question_quote.strip() or self.question_quote not in public["question"]:
            raise ValueError("target review has no exact question grounding")
        if self.scenario_quote is not None and (
            not self.scenario_quote.strip() or self.scenario_quote not in public["scenario"]
        ):
            raise ValueError("target review has no exact scenario grounding")


@dataclass(frozen=True)
class ClauseReview:
    target_sha256: str
    clause_sha256: str
    operation: Operation
    relation: Relation
    rule_quote: str
    reason: str


@dataclass(frozen=True)
class Coverage:
    state: CoverageState
    eligible: tuple[policy.RuleEntry, ...]
    dispositions: dict[str, str]


def target_pin(target: policy.Target, review: TargetReview) -> str:
    return digest(
        canonical(
            {
                "review": asdict(review),
                "scope": asdict(target.scope),
                "operative_on": target.operative_on.isoformat(),
            }
        )
    )


def clause_pin(entry: policy.RuleEntry) -> str:
    rule = entry.candidate.rule
    _, identity = rule.source._excerpt("Archived rule")
    return digest(
        canonical(
            {
                "scope": asdict(entry.scope),
                "document": identity,
                "effective_from": rule.effective_from.isoformat(),
                "effective_until": rule.effective_until.isoformat()
                if rule.effective_until
                else None,
                "role": entry.candidate.role,
                "channels": sorted(entry.candidate.channels),
                "channel_scope_complete": entry.candidate.channel_scope_complete,
            }
        )
    )


def review_coverage(
    public: dict[str, Any],
    target: policy.Target,
    reviewed_target: TargetReview,
    catalogue: tuple[policy.RuleEntry | policy.RecordEntry, ...],
    reviews: tuple[ClauseReview, ...],
) -> Coverage:
    """Validate review bindings, then distinguish governing coverage from related excerpts.

    Exact quotes bind human or independently reviewed judgments to archive bytes.
    Semantic applicability and any unestablished preconditions still require review.
    """
    reviewed_target.verify(public)
    if (
        target.public_sha256 != reviewed_target.public_sha256
        or type(target.operative_on) is not date
    ):
        raise ValueError("expected an exact original target and operative date")
    if len(catalogue) > policy.MAX_CATALOGUE_ROWS:
        raise ValueError("catalogue exceeds the registered retrieval limit")
    entries: dict[str, policy.RuleEntry] = {}
    for item in catalogue:
        if not isinstance(item, policy.RuleEntry) or item.scope != target.scope:
            continue
        key = clause_pin(item)
        if key in entries:
            raise ValueError("duplicate clause identity")
        entries[key] = item
    by_pin = {row.clause_sha256: row for row in reviews}
    if len(by_pin) != len(reviews) or not by_pin.keys() <= entries.keys():
        raise ValueError("duplicate or unbound clause review")
    pin = target_pin(target, reviewed_target)
    eligible, outcomes = [], {}
    for key, entry in entries.items():
        rule = entry.candidate.rule
        review = by_pin.get(key)
        if review is not None:
            whole, _ = rule.source._excerpt("Archived rule")
            excerpt = whole.partition("\n")[2]
            if (
                review.target_sha256 != pin
                or review.relation not in {"governs", "related", "outside"}
                or not review.rule_quote.strip()
                or review.rule_quote not in excerpt
                or not review.reason.strip()
            ):
                raise ValueError("clause review does not ground the reviewed relation")
        day = target.operative_on
        if day < max(rule.source.document_date, rule.effective_from) or (
            rule.effective_until is not None and day >= rule.effective_until
        ):
            outcomes[key] = "outside_operative_window"
        elif review is None:
            outcomes[key] = "unreviewed"
        elif review.relation == "governs" and review.operation == reviewed_target.operation:
            eligible.append(entry)
            outcomes[key] = "governs"
        elif review.relation in {"related", "governs"}:
            outcomes[key] = "related"
        else:
            outcomes[key] = "outside"
    state: CoverageState
    if eligible:
        state = "governing_clause"
    elif "unreviewed" in outcomes.values():
        state = "review_needed"
    elif "related" in outcomes.values():
        state = "related_only"
    else:
        state = "no_applicable_entry"
    return Coverage(state, tuple(eligible), outcomes)


def choose(
    first: source.SourceReviewCapture | None,
    compact: dict[str, Any],
    target: policy.Target,
    reviewed_target: TargetReview,
    catalogue: tuple[policy.RuleEntry | policy.RecordEntry, ...],
    reviews: tuple[ClauseReview, ...],
) -> policy.Choice:
    """Use the received gap and admit a rule only after reviewed operation alignment."""
    if compact.get("answer") not in {"yes", "no", "abstain", "failure"}:
        raise ValueError("expected a frozen compact result")
    if compact["answer"] != "abstain" or first is None:
        return policy.Choice("preserve", "compact_committed_or_routing_unavailable")
    public = qa._strict(first.request_bytes)["public"]
    review = review_coverage(public, target, reviewed_target, catalogue, reviews)
    route = dated.route_gap(first)
    if route.action == "lookup_rule":
        if not review.eligible:
            return policy.Choice("lookup_rule", f"reviewed_coverage:{review.state}", lookups=1)
        choice = policy.choose(first, compact, target, review.eligible)
        reason = (
            "ranked_after_reviewed_operation_match"
            if choice.addition
            else "no_new_ranked_governing_clause"
        )
        return replace(choice, reason=reason)
    records = tuple(row for row in catalogue if isinstance(row, policy.RecordEntry))
    return policy.choose(first, compact, target, records)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "evaluate", "close"))
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    spec = read(args.input)
    if set(spec) != {
        "catalogue",
        "catalogue_sha256",
        "compact",
        "fixed_review",
        "target",
        "target_review",
        "clause_reviews",
    }:
        raise ValueError("expected only the reviewed acquisition inputs")
    path = args.input.parent / spec["catalogue"]
    raw = path.read_bytes()
    if digest(raw) != spec["catalogue_sha256"]:
        raise ValueError("catalogue does not match its registration")
    rows = json.loads(raw)
    if not isinstance(rows, list) or len(rows) > policy.MAX_CATALOGUE_ROWS:
        raise ValueError("invalid catalogue size")
    for row in rows:
        start, end = row["span"]
        limit = policy.MAX_EXCERPT_CHARS if row["kind"] == "source" else 1200
        if not 0 < end - start <= limit:
            raise ValueError("catalogue excerpt exceeds its registered bound")
    catalogue = tuple(policy._entry(path.parent, row) for row in rows)
    target_info = spec["target"]
    target = policy.Target(
        **(
            target_info
            | {
                "scope": policy.ScopeKey(**target_info["scope"]),
                "operative_on": date.fromisoformat(target_info["operative_on"]),
            }
        ),
    )
    reviewed = spec["target_review"]
    review = TargetReview(**(reviewed | {"operation": Operation(**reviewed["operation"])}))
    clauses = tuple(
        ClauseReview(**(row | {"operation": Operation(**row["operation"])}))
        for row in spec["clause_reviews"]
    )
    first = acquisition._capture(args.input.parent, spec["fixed_review"])
    choice = choose(first, spec["compact"], target, review, catalogue, clauses)
    selection = choice.ledger() | {"protocol": "compact-acquisition-reviewed-operation-v2"}
    acquisition.run(
        args.mode, spec, first, choice.addition, args.out, args.reviews, selection=selection
    )


if __name__ == "__main__":
    main()
