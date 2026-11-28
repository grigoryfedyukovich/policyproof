"""Run one label-blind acquisition against a pinned source and record catalogue."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

from bench import answer_specific_dated_rule_recovery as dated
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source
from bench import portfolio_evidence_acquisition as acquisition
from bench.answer_specific_record_answer import DatedSourceText
from bench.roadmap_full_inputs import canonical, digest, read

PROTOCOL = "compact-acquisition-candidate-v1"
MAX_CATALOGUE_ROWS = 128
MAX_EXCERPT_CHARS = 6000


@dataclass(frozen=True)
class ScopeKey:
    entity: str
    action: str
    jurisdiction: str
    scope: str

    def __post_init__(self) -> None:
        if any(
            not isinstance(value, str) or not value.strip() or not value.isprintable()
            for value in (self.entity, self.action, self.jurisdiction, self.scope)
        ):
            raise ValueError("the entity, action, jurisdiction and scope must be explicit")


@dataclass(frozen=True)
class Target:
    public_sha256: str
    scope: ScopeKey
    operative_on: date
    # A versioned event/status key derived from the original case. Absence routes to clarification.
    record_key: str | None = None


@dataclass(frozen=True)
class RuleEntry:
    scope: ScopeKey
    candidate: dated.RuleCandidate


@dataclass(frozen=True)
class RecordEntry:
    scope: ScopeKey
    record_key: str
    # One exact observation date, distinct from publication or capture.
    observed_on: date
    source: DatedSourceText


@dataclass(frozen=True)
class Choice:
    action: Literal["preserve", "lookup_rule", "lookup_record", "clarify_fact"]
    reason: str
    lookups: int = 0
    matches: int = 0
    identity: dict[str, Any] | None = None
    addition: acquisition.AddedRule | acquisition.ReportedFact | None = None

    def ledger(self) -> dict[str, Any]:
        return {
            "protocol": PROTOCOL,
            "action": self.action,
            "reason": self.reason,
            "lookups": self.lookups,
            "matches": self.matches,
            "identity": self.identity,
        }


def choose(
    first: source.SourceReviewCapture,
    compact: dict[str, Any],
    target: Target | None,
    catalogue: tuple[RuleEntry | RecordEntry, ...],
) -> Choice:
    """Use one ranked rule lookup or exact record join, then stop for this case."""
    route = dated.route_gap(first)
    public = qa._strict(first.request_bytes)["public"]
    if target is not None and (
        target.public_sha256 != digest(canonical(public)) or type(target.operative_on) is not date
    ):
        raise ValueError("target does not bind the original case and exact operative date")
    if compact.get("answer") not in ("yes", "no", "abstain", "failure"):
        raise ValueError("expected a frozen compact result")
    if len(catalogue) > MAX_CATALOGUE_ROWS:
        raise ValueError("catalogue exceeds the registered retrieval limit")
    if compact["answer"] != "abstain":
        return Choice("preserve", "compact_already_committed_or_unavailable")
    if route.action == "pass_through":
        return Choice("preserve", "no_supported_acquisition_gap")
    if target is None:
        return Choice("preserve", "applicability_context_unavailable")
    if route.action == "lookup_rule":
        candidates = tuple(
            row.candidate
            for row in catalogue
            if isinstance(row, RuleEntry) and row.scope == target.scope
        )
        ranked = dated.rank_rule_candidates(
            first, operative_on=target.operative_on, candidates=candidates, ranking="weighted"
        )
        if not ranked:
            return Choice("lookup_rule", "no_applicable_ranked_clause", lookups=1)
        addition = acquisition.AddedRule(target.operative_on, ranked[0].rule)
        plan = acquisition.prepare(first, addition)
        assert plan is not None
        return Choice(
            "lookup_rule", "selected_top_applicable_clause", 1, len(ranked), plan.identity, addition
        )
    if not target.record_key:
        return Choice("clarify_fact", "case_fact_requires_authorized_clarification")
    records = tuple(
        row
        for row in catalogue
        if isinstance(row, RecordEntry)
        and row.scope == target.scope
        and row.record_key == target.record_key
        and row.observed_on == target.operative_on
        and row.source.document_date <= target.operative_on
    )
    if len(records) != 1:
        reason = "record_unavailable" if not records else "record_identity_ambiguous"
        return Choice("lookup_record", reason, 1, len(records))
    (record,) = records
    text, pin = record.source._excerpt("Archived record")
    identity = {
        **pin,
        "observed_on": record.observed_on.isoformat(),
        "record_key": record.record_key,
        "scope": asdict(record.scope),
    }
    report = acquisition.ReportedFact(
        "record-" + digest(canonical(identity))[:24], text.partition("\n")[2]
    )
    plan = acquisition.prepare(first, report)
    if plan is None:
        return Choice("lookup_record", "record_adds_no_case_fact", 1, 1, identity)
    return Choice("lookup_record", "selected_exact_record", 1, 1, identity, report)


def _entry(base: Path, row: dict[str, Any]) -> RuleEntry | RecordEntry:
    kind = row["kind"]
    shared = {
        "kind",
        "scope",
        "document",
        "document_id",
        "document_date",
        "document_sha256",
        "span",
    }
    typed = {
        "source": {
            "effective_from",
            "effective_until",
            "role",
            "channels",
            "channel_scope_complete",
        },
        "record": {"record_key", "observed_on"},
    }
    if kind not in typed or set(row) != shared | typed[kind]:
        raise ValueError("each catalogue row must use the evidence-only schema")
    scope = ScopeKey(**row["scope"])
    if kind == "source":
        addition = acquisition._addition(base, row | {"operative_on": row["effective_from"]})
        assert isinstance(addition, acquisition.AddedRule)
        rule = addition.rule
        rule.source._excerpt("Archived policy")
        return RuleEntry(
            scope,
            dated.RuleCandidate(
                rule, row["role"], frozenset(row["channels"]), row["channel_scope_complete"]
            ),
        )
    document = DatedSourceText(
        row["document_id"],
        date.fromisoformat(row["document_date"]),
        (base / row["document"]).read_bytes(),
        row["document_sha256"],
        (tuple(row["span"]),),
    )
    document._excerpt("Archived record")
    return RecordEntry(scope, row["record_key"], date.fromisoformat(row["observed_on"]), document)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "evaluate", "close"))
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    spec = read(args.input)
    if set(spec) != {"catalogue", "catalogue_sha256", "compact", "fixed_review", "target"}:
        raise ValueError("expected only the registered candidate inputs")
    base = args.input.parent
    path = base / spec["catalogue"]
    raw_catalogue = path.read_bytes()
    if digest(raw_catalogue) != spec["catalogue_sha256"]:
        raise ValueError("catalogue does not match its registration")
    rows = json.loads(raw_catalogue)
    if not isinstance(rows, list) or len(rows) > MAX_CATALOGUE_ROWS:
        raise ValueError("invalid catalogue size")
    for row in rows:
        start, end = row["span"]
        limit = MAX_EXCERPT_CHARS if row["kind"] == "source" else 1200
        if not 0 < end - start <= limit:
            raise ValueError("catalogue excerpt exceeds its registered bound")
    catalogue = tuple(_entry(path.parent, row) for row in rows)
    target = None
    if raw := spec["target"]:
        target = Target(
            **(
                raw
                | {
                    "scope": ScopeKey(**raw["scope"]),
                    "operative_on": date.fromisoformat(raw["operative_on"]),
                }
            ),
        )
    first = acquisition._capture(base, spec["fixed_review"])
    choice = choose(first, spec["compact"], target, catalogue)
    acquisition.run(
        args.mode, spec, first, choice.addition, args.out, args.reviews, selection=choice.ledger()
    )


if __name__ == "__main__":
    main()
