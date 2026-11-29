"""Replay the combined portfolio on the complete frozen ConditionalQA enrollment."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

from bench.answer_specific_record_answer import DatedPolicyText, DatedSourceText
from bench.answer_specific_source_audit import SourceReviewCapture
from bench.portfolio_aggregate import (
    CHECKED_ORDER,
    HISTORICAL,
    MISSING,
    ORDER,
    Candidate,
    aggregate,
    candidate,
    choose,
    compact_first,
)
from bench.portfolio_aggregate_reviews import ArchiveReviews
from bench.portfolio_evidence_acquisition import AddedRule, evaluate
from bench.portfolio_replay import BINARY
from bench.portfolio_runtime import Packet
from bench.portfolio_runtime import evaluate as evaluate_ordinary
from bench.portfolio_scoring import _metric, _source_metrics
from bench.roadmap_full_inputs import digest, load_corpus, policy_id, seal

ORDERS = {
    "A>B>C": ("A", "B", "C"),
    "A>nov17>B>C": HISTORICAL,
    "N>R>R2": ("N", "R", "R2"),
    "same_pool_without_checks": ORDER,
}
EXPECTED_PUBLISHED = {
    "archive_integrated": (81, 10, 15, 0),
    "integrated": (81, 9, 16, 0),
    "compact_first": (60, 8, 38, 0),
    "A>B>C": (75, 7, 24, 0),
    "A>nov17>B>C": (79, 9, 18, 0),
    "N>R>R2": (76, 10, 20, 0),
}
OUTCOMES = ("TP", "TN", "FP", "FN", "abstain", "failure", "missing")
Rows = Mapping[str, Mapping[str, Any]]


class Files:
    """Read source evidence and retain SHA-256 provenance for the replay."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.pins: dict[str, str] = {}

    def raw(self, path: str | Path) -> bytes:
        raw = (self.root / path).read_bytes()
        pin = digest(raw)
        if self.pins.setdefault(str(path), pin) != pin:
            raise ValueError(f"archive input changed during replay: {path}")
        return raw

    def read(self, path: str | Path) -> Any:
        return json.loads(self.raw(path))

    def sha256(self, path: str | Path) -> str:
        self.read(path)
        return self.pins[str(path)]


def lane(files: Files, path: str, key: str | None = None) -> dict[str, Candidate]:
    captures = files.read(path)["outcomes"]
    if key is not None:
        captures = captures[key]
    return {case: candidate(row) for case, row in captures.items()}


def saved_review(files: Files, spec: dict[str, Any]) -> SourceReviewCapture:
    root = Path(spec["path"])
    request = files.raw(root / "request.json")
    reply = files.raw(root / "response.json")
    terminal = files.raw(root / "terminal.json")
    for raw, field in (
        (request, "request_sha256"),
        (reply, "raw_sha256"),
        (terminal, "terminal_sha256"),
    ):
        if digest(raw) != spec[field]:
            raise ValueError(f"saved source review changed: {root}")
    capture = json.loads(terminal)
    if capture["status"] != "completed":
        raise ValueError(f"expected a complete source review for {root}")
    return SourceReviewCapture(request, reply, capture["receipt"])


def reviewed_rule_recoveries(
    run: Files,
    evidence: Files,
    cases: Rows,
    policies: Mapping[str, str],
    corpus_pins: Mapping[str, str],
    compact: Mapping[str, Candidate],
    anchor: Mapping[str, Candidate],
) -> tuple[dict[str, Candidate], dict[str, Any], dict[str, dict[str, str]]]:
    """Recheck the saved exact-question publisher additions and scope receipts."""
    path = "paired-evidence-archive-v1/registration.json"
    reg = run.read(path)
    if reg["historical_corpus_sha256"] != corpus_pins:
        raise ValueError("publisher recovery registration uses a different corpus")
    archived = run.read("paired-evidence-archive-v1/results.json")["source_pairs"]
    results, decisions, sources = {}, {}, {}
    for index, row in reg["source_pairs"].items():
        if row["cohort"] != "natural_benchmark":
            continue
        spec = row["inputs"]
        alias = row["case_alias"]
        if digest(evidence.raw(spec["publisher"])) != spec["publisher_sha256"]:
            raise ValueError(f"saved publisher changed for {index}")
        first, follow = (saved_review(evidence, spec[key]) for key in ("original", "augmented"))
        scope = saved_review(evidence, spec["scope"]) if "scope" in spec else None
        before = json.loads(first.request_bytes)["public"]
        after = json.loads(follow.request_bytes)["public"]
        case = cases[alias]
        policy = policies[case["url"]]
        if before["policy_text"] != policy or any(
            before[key] != case[key] or after[key] != case[key] for key in ("question", "scenario")
        ):
            raise ValueError(
                f"publisher review does not match the exact original input for {index}"
            )
        day = date.fromisoformat(row["operative_on"])
        prefix = policy + f"\n\nPolicy applicable on {day}\n\nPolicy source "
        if not after["policy_text"].startswith(prefix):
            raise ValueError(f"publisher edition or policy prefix changed for {index}")
        heading, clause = after["policy_text"][len(prefix) :].split("\n", 1)
        source, edition = heading.rsplit(" (", 1)
        published = date.fromisoformat(edition.removesuffix(")"))
        raw = clause.encode()
        if digest(raw) != row["source_excerpt_sha256"]:
            raise ValueError(f"publisher excerpt changed for {index}")
        addition = AddedRule(
            day,
            DatedPolicyText(
                DatedSourceText(source, published, raw, digest(raw), ((0, len(clause)),)),
                published,
            ),
        )
        baseline, _ = compact_first(compact.get(alias, MISSING), anchor.get(alias, MISSING))
        if baseline.answer not in {"abstain", "failure"}:
            continue
        checked = evaluate(
            first,
            baseline.result or {"answer": baseline.answer},
            addition,
            follow,
            scope_review=scope,
        )
        previous = archived[index]["result"]
        if (
            checked["added_evidence_answer"] != previous["added_evidence_answer"]
            or checked["evidence_identity"]["source_snapshot_sha256"]
            != row["source_snapshot_sha256"]
        ):
            raise ValueError(f"saved publisher outcome or identity did not reproduce for {index}")
        decisions[alias] = checked
        if checked["added_evidence_answer"] in BINARY:
            identity = "archive-" + digest(raw)[:24]
            sources[alias] = {identity: clause}
            results[alias] = Candidate(
                "completed",
                checked["added_evidence_answer"],
                {
                    "answer": checked["added_evidence_answer"],
                    "rationale": checked["followup_rationale"],
                    "evidence": {"source": identity, "quote": clause},
                },
                spec["augmented"]["request_sha256"],
            )
    return results, decisions, sources


def checked_sources(
    cases: Rows,
    policies: Mapping[str, str],
    evidence_views: Rows,
    view: str,
) -> dict[str, dict[str, str]]:
    sources = {}
    for alias, row in evidence_views[view].items():
        public = cases[alias]
        if any(row[field] != public[field] for field in ("question", "scenario", "url")):
            raise ValueError(f"supplemental evidence uses a different input for {alias}/{view}")
        extra = {}
        for item in row["evidence"]:
            source = policies[item["source_url"]]
            start, end = item["start"], item["end"]
            if (
                not 0 <= start < end <= len(source)
                or item["text"] != source[start:end]
                or item["source_sha256"] != digest(source.encode())
            ):
                raise ValueError(f"supplemental source span changed for {alias}/{view}")
            extra[item["candidate_id"]] = item["text"]
        sources[alias] = extra
    return sources


def supporting_evidence(
    saved: Candidate,
    public: Mapping[str, str],
    policy: str,
    extra: Mapping[str, str],
) -> dict[str, Any]:
    result = saved.result
    if result is None:
        return {"status": "no_saved_result", "citations": [], "grounds": []}
    sources = {policy_id(policy): policy, "Q": public["question"], "S": public["scenario"], **extra}
    scope = result.get("scope_evidence")
    scope = scope if isinstance(scope, Mapping) else {}
    groups = (result.get("decisive_grounds"), scope.get("other_grounds"))
    grounds = [
        ground
        for group in groups
        if isinstance(group, list)
        for ground in group
        if isinstance(ground, Mapping)
    ]
    citations = [result.get("evidence"), result.get("route_evidence")]
    citations.extend(
        citation
        for ground in grounds
        if isinstance(items := ground.get("evidence"), list)
        for citation in items
    )
    bound, invalid, seen = [], [], set()
    for citation in citations:
        if not isinstance(citation, Mapping):
            continue
        quote, source = citation.get("quote"), citation.get("source")
        if not isinstance(quote, str) or not isinstance(source, str) or (source, quote) in seen:
            continue
        seen.add((source, quote))
        recorded = {"source": source, "quote": quote}
        if quote.strip() and quote in sources.get(source, ""):
            bound.append(recorded)
        else:
            invalid.append(recorded)
    target = scope.get("interpretation")
    return {
        "status": "exact_spans_bound" if bound else "no_bound_citation",
        "citations": bound,
        "unbound_citations": invalid,
        "grounds": grounds,
        "archived_proposition": result.get("proposition"),
        "archived_target_mode": target.get("mode") if isinstance(target, Mapping) else None,
    }


def _published(rows: Rows, method: str) -> dict[str, int]:
    counts = Counter(
        "missing"
        if row["answers"][method] == "missing"
        else _metric(row["answers"][method], row["published"])
        for row in rows.values()
        if row["published"] in BINARY
    )
    return {
        "positions": counts.total(),
        **{key: counts[key] for key in OUTCOMES},
        "correct": counts["TP"] + counts["TN"],
        "wrong": counts["FP"] + counts["FN"],
    }


def _preservation(rows: Rows, baseline: str) -> dict[str, Any]:
    transitions: Counter[str] = Counter()
    cases = []
    for alias, row in rows.items():
        before, after, gold = (
            row["answers"][baseline],
            row["answers"]["integrated"],
            row["published"],
        )
        if gold not in BINARY:
            continue
        old = _published_status(before, gold)
        new = _published_status(after, gold)
        transition = f"{old} -> {new}"
        transitions[transition] += 1
        decision = row["integrated"]
        cases.append(
            {
                "case_id": alias,
                "index_id": row["index_id"],
                "published": gold,
                "saved_original_source_reference": row["saved_original_source_reference"],
                "before": before,
                "after": after,
                "transition": transition,
                "why": decision["reason"],
                "selected_lane": decision["selected_capture_lane"],
                "blocked_lanes": decision["blocked_lanes"],
                "incomplete_lanes": decision["incomplete_lanes"],
                "before_archive_lane": row["archive_integrated"]["selected_capture_lane"],
                "after_archive_lane": decision["selected_capture_lane"],
                "conditional_or_criteria": bool(decision["qualified_or_criteria"]),
            }
        )
    return {"transitions": dict(transitions), "by_case": cases}


def _published_status(answer: str, gold: str) -> str:
    if answer in BINARY:
        return "correct" if answer == gold else "wrong"
    return answer


def replay(corpus: Path, november26: Files, november25: Files) -> dict[str, Any]:
    cases, policies, labels, pins = load_corpus(corpus)
    for file in (november26, november25):
        if (
            file.read("registration.json")["corpus_sha256"] != pins
            or file.read("public-cases.json") != cases
        ):
            raise ValueError("registered corpus or original input bytes differ")
    historical = november25.read("historical-comparison.json")["by_development_id"]
    saved_historical = november26.read("historical-replay.json")["frozen_outputs_by_case"]
    if saved_historical != historical:
        raise ValueError("saved historical label and candidate join differs")
    fixed = {
        row["index_id"]: row["published"] for row in labels.values() if row["published"] in BINARY
    }
    if (
        len(cases) != 1089
        or len(fixed) != 106
        or fixed != {key: row["gold"] for key, row in historical.items()}
    ):
        raise ValueError("the full enrollment or fixed published comparison does not match")

    lanes = {
        "A": lane(november25, "01-original/collection.json", "A"),
        "B": lane(november25, "04-final/collection.json", "B"),
        "C": lane(november25, "04-final/collection.json", "C"),
        "N": lane(november26, "01-anchor/collection-citations-v2.json"),
        "R": lane(november26, "02-exact-repeat/collection.json"),
        "R2": lane(november26, "04-matched-repeat/collection.json", "R2"),
        "nov17": {},
    }
    for alias, label in labels.items():
        index = label["index_id"]
        if index not in historical:
            continue
        row = historical[index]
        for arm in ("A", "B", "C"):
            stored = lanes[arm].get(alias, MISSING)
            if (stored.answer or "failure") != row[arm]:
                raise ValueError(f"historical result and capture differ for {index}/{arm}")
        lanes["nov17"][alias] = Candidate("archived_outcome_only", row["nov17"])

    views = november25.read("matched-public-packets.json")
    extra = {
        arm: checked_sources(cases, policies, views, view)
        for arm, view in (
            ("B", "B"),
            ("C", "C_and_D"),
        )
    }
    source_review_files = Files(november26.root.parent)
    recovered, recovery_decisions, extra["reviewed_rule"] = reviewed_rule_recoveries(
        november26,
        source_review_files,
        cases,
        policies,
        pins,
        lanes["R2"],
        lanes["N"],
    )
    lanes["reviewed_rule"] = recovered
    archive = ArchiveReviews(november26, cases, policies, lanes)
    archive.admission()
    archive.guarded_routes()
    archive.scoped_thresholds()
    economy = november26.read("economy-replay.json")["profiles"]["compact_failure_recovery"]
    saved_changes = economy["changes"]
    changes = {}
    ledger = {}
    for alias, public in cases.items():
        label = labels[alias]
        pool = {name: captures.get(alias, MISSING) for name, captures in lanes.items()}
        base, recovery = compact_first(pool["R2"], pool["N"])
        if recovery != "R2":
            changes[alias] = base.answer
        pool["compact_first"] = base
        integrated = aggregate(
            pool, tuple(archive.findings.get(alias, ())), compact_origin=recovery
        )
        archived = aggregate(
            pool,
            tuple(archive.findings.get(alias, ())),
            compact_origin=recovery,
            require_response=False,
        )
        comparisons = {method: choose(pool, order)[0] for method, order in ORDERS.items()}
        selected = integrated["selected_capture_lane"]
        policy = policies[public["url"]]
        evidence = {
            arm: supporting_evidence(value, public, policy, extra.get(arm, {}).get(alias, {}))
            for arm, value in pool.items()
            if arm != "compact_first"
        }
        integrated["selected_support"] = evidence.get(selected)
        # Keep the ordinary path blind to all historic reviews, including the
        # reviewed publisher recovery. Legacy replies lack the new bindings.
        ordinary = evaluate_ordinary(
            Packet(question=public["question"], scenario=public["scenario"], policy=policy),
            [pool[arm].result for arm in ORDER if pool[arm].result is not None],
        )
        ordinary_summary = {
            key: ordinary[key]
            for key in (
                "answer",
                "unchecked_answer",
                "verification",
                "trace",
                "conditions",
            )
        }
        ledger[alias] = {
            "index_id": label["index_id"],
            "split": label["split"],
            "policy_url": public["url"],
            "published": label["published"],
            "saved_original_source_reference": historical.get(label["index_id"], {}).get(
                "original_source_reference"
            ),
            "compact_capture_lane": recovery,
            "candidates": {
                arm: asdict(value) for arm, value in pool.items() if arm != "compact_first"
            },
            "candidate_evidence": evidence,
            "reviewed_rule_recovery": recovery_decisions.get(alias),
            "archive_integrated": archived,
            "integrated": integrated,
            "ordinary_cached": ordinary_summary,
            "answers": {
                **comparisons,
                "compact_first": base.answer or "missing",
                "integrated": integrated["answer"],
                "archive_integrated": archived["answer"],
            },
        }
    if changes != saved_changes:
        raise ValueError("execution-only compact recovery differs from saved replay")

    methods = ("compact_first", *ORDERS, "archive_integrated", "integrated")
    comparison = {method: _published(ledger, method) for method in methods}
    for method, expected in EXPECTED_PUBLISHED.items():
        actual = comparison[method]
        if tuple(actual[key] for key in ("correct", "wrong", "abstain", "failure")) != expected:
            raise ValueError(f"published comparison differs for {method}: {actual}")
    return {
        "case_count": len(ledger),
        "selection_order": CHECKED_ORDER,
        "corpus_sha256": pins,
        "archive_sha256": {
            "november25": november25.pins,
            "november26": november26.pins,
            "source_review_evidence": source_review_files.pins,
        },
        "published_fixed_106": comparison,
        "all_position_outcomes": {
            method: dict(Counter(row["answers"][method] for row in ledger.values()))
            for method in methods
        },
        "saved_source_assessments": {
            method: _source_metrics(
                (row["answers"][method], "hold" if reference == "abstain" else reference)
                for row in ledger.values()
                if row["answers"][method] != "missing"
                if (reference := row["saved_original_source_reference"]) in {"yes", "no", "abstain"}
            )
            for method in methods
        },
        "capture_status_by_lane": {
            arm: dict(Counter(row["candidates"][arm]["status"] for row in ledger.values()))
            for arm in lanes
        },
        "ordinary_cached": {
            "positions": len(ledger),
            "fresh_executions": 0,
            "verification_counts": dict(
                Counter(row["ordinary_cached"]["verification"] for row in ledger.values())
            ),
        },
        "checked_consequence_counts": dict(
            Counter(
                item["status"] for row in ledger.values() for item in row["integrated"]["findings"]
            )
        ),
        "preservation": {
            baseline: _preservation(ledger, baseline)
            for baseline in (
                "compact_first",
                "A>nov17>B>C",
                "same_pool_without_checks",
                "archive_integrated",
            )
        },
        "new_replay_model_sessions": 0,
        "new_replay_model_tokens": 0,
        "archived_compact_cost": economy["cost"],
        "rows": ledger,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--november25", type=Path, required=True)
    parser.add_argument("--november26", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = replay(args.corpus, Files(args.november26), Files(args.november25))
    rows = result.pop("rows")
    preservation = result.pop("preservation")
    seal(args.output / "ledger.json", {"case_count": len(rows), "rows": rows})
    seal(args.output / "preservation.json", preservation)
    seal(args.output / "comparison.json", result)
    print(
        json.dumps(
            {
                key: result[key]
                for key in (
                    "case_count",
                    "published_fixed_106",
                    "checked_consequence_counts",
                )
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
