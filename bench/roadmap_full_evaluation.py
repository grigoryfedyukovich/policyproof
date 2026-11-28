"""Score frozen roadmap lanes and write evaluator-only results."""

from __future__ import annotations

import os
import re
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.parse import urlsplit

from bench.roadmap_comparison_score import ARMS, REFERENCES, score_roadmap_comparison
from bench.roadmap_full_inputs import canonical, seal

_REFERENCE_LANES = {"A": "referenceA", "B": "referenceB", "C": "referenceC", "D": "referenceC"}
_WORD = re.compile(r"[^\W_]+")
_LANES = (*ARMS, "referenceA", "referenceB", "referenceC")
_ZERO_CALL_COST = {"model_calls": 0, "tokens": 0, "latency_ms": 0}


def _policy_cluster(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.netloc.lower().removeprefix('www.')}{parts.path.rstrip('/')}"


def _answer(lane: Mapping[str, Any], *, evaluator: bool = False) -> str:
    result = lane.get("result")
    answer = result.get("answer") if isinstance(result, Mapping) else None
    if evaluator:
        if answer in ("hold", "abstain"):
            return "hold"
        return str(answer) if answer in ("yes", "no") else "unadjudicated"
    return str(answer) if answer in ("yes", "no", "abstain") else "failure"


def _evidence(lane: Mapping[str, Any]) -> Mapping[str, Any] | None:
    result = lane.get("result")
    evidence = result.get("evidence") if isinstance(result, Mapping) else None
    return evidence if isinstance(evidence, Mapping) else None


def _overlap(candidate: Mapping[str, Any], reference: Mapping[str, Any]) -> bool | None:
    """Return positive structural corroboration when independent quotes overlap."""
    if _answer(candidate) not in ("yes", "no") or _answer(candidate) != _answer(
        reference, evaluator=True
    ):
        return None
    cited, expected = _evidence(candidate), _evidence(reference)
    if cited is None or expected is None or cited.get("source") != expected.get("source"):
        return None
    source, quote, expected_quote = cited.get("source"), cited.get("quote"), expected.get("quote")
    if (
        not isinstance(source, str)
        or not source
        or not isinstance(quote, str)
        or not isinstance(expected_quote, str)
    ):
        return None
    actual = _WORD.findall(quote.casefold())
    target = _WORD.findall(expected_quote.casefold())
    if actual == target and len(actual) >= 4:
        return True
    width = 6
    spans = {tuple(actual[i : i + width]) for i in range(len(actual) - width + 1)}
    if any(tuple(target[i : i + width]) in spans for i in range(len(target) - width + 1)):
        return True
    return None


def _combined_cost(base: Mapping[str, Any], extra: Mapping[str, Any]) -> dict[str, Any]:
    if not extra or extra.get("model_calls") == 0:
        return dict(base)
    if base.get("model_calls") == 0:
        return dict(extra)
    return {unit: base[unit] + extra[unit] for unit in sorted(base.keys() & extra.keys())}


def _status(lane: Mapping[str, Any]) -> str:
    return str(lane.get("status", "missing"))


def _measured(value: Mapping[str, Any] | None) -> dict[str, Any]:
    return {key: amount for key, amount in (value or {}).items() if amount is not None}


def _reference_disposition(base: str, expanded: str) -> str:
    if "unadjudicated" in (base, expanded):
        return "unadjudicated"
    if base == expanded:
        return "unchanged"
    if base == "hold":
        return "hold_to_binary"
    if expanded == "hold":
        return "binary_to_hold"
    return "polarity_changed"


def _physical_lane_cost(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    units = sorted({unit for row in rows for unit in row})
    return {
        unit: {
            "observed_total": sum(row[unit] for row in rows if unit in row),
            "observed_rows": sum(unit in row for row in rows),
            "registered_rows": len(rows),
        }
        for unit in units
    }


def _report(report: Mapping[str, Any]) -> str:
    full = report["score"]
    dev = report["published_dev_score"]
    lines = [
        "# ConditionalQA full-corpus roadmap comparison",
        "",
        f"Registered cases: **{full['case_count']}**. Published development cases: **{dev['case_count']}**.",
        "",
        "Full-corpus references are independent model readings of each arm's frozen sources. "
        "An evidence match records same-source quote overlap as a structural corroboration check.",
        "",
        "| Arm | Correct polarity | Wrong polarity | Abstentions | Unsupported | Failures | Unadjudicated references | Matching quotes |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for arm in ARMS:
        row = full["arms"][arm]
        lines.append(
            f"| {arm} | {row['polarity_correct']} | {row['wrong']} | {row['outcome_counts']['abstain']} | "
            f"{row['unsupported_commitment']} | {row['failure']} | {row['unadjudicated_reference_cases']} | "
            f"{row['grounded_correct']} |"
        )
    lines.extend(
        [
            "",
            "| Pair | Grounding-only | Abstentions recovered | Wrong commitments corrected | Correct commitments lost | Unsupported | Failures | Changed reference |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    metrics = (
        "grounding_only_support",
        "abstention_recovered",
        "wrong_commitment_corrected",
        "correct_commitment_lost",
        "unsupported_commitment",
        "failure",
        "reference_changed",
    )
    for contrast, row in full["contrasts"].items():
        counts = row["transition_counts"]
        lines.append("| " + " | ".join([contrast, *(str(counts[key]) for key in metrics)]) + " |")
    lines.extend(
        [
            "",
            "## Supplemental evidence and logical model cost",
            "",
            "| Arm | Supplemental sources | Model calls | Tokens | Cumulative model latency (ms) |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for arm in ARMS:
        cost = full["arms"][arm]["cost"]
        values = []
        for key in ("supplemental_sources", "model_calls", "tokens", "latency_ms"):
            item = cost.get(key, {})
            total = item.get("complete_total")
            if total is None and item.get("observed_total") is not None:
                values.append(f"{item['observed_total']:g} across {item['observed_cases']} cases")
            else:
                values.append(f"{total:g}" if total is not None else "Unavailable")
        lines.append("| " + " | ".join([arm, *values]) + " |")
    lines.extend(
        [
            "",
            "## Published development polarity",
            "",
            "| Arm | Correct | Wrong | Abstentions | Failures |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for arm in ARMS:
        row = dev["arms"][arm]
        lines.append(
            f"| {arm} | {row['polarity_correct']} | {row['wrong']} | "
            f"{row['outcome_counts']['abstain']} | {row['failure']} |"
        )
    lines.extend(
        [
            "",
            "The evaluation JSON records each case, reference disposition, and measured cost coverage. "
            "Logical arm costs include applicable shared diagnostic and acquisition stages. Physical "
            "lane accounting records each captured stage once.",
            "",
        ]
    )
    return "\n".join(lines)


def evaluate(
    root: str | Path,
    cases: Mapping[str, Mapping[str, Any]],
    labels: Mapping[str, Mapping[str, Any]],
    a: Mapping[str, Mapping[str, Mapping[str, Any]]],
    final: Mapping[str, Mapping[str, Mapping[str, Any]]],
    acquisition: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Score the terminal ledgers offline and write deterministic evaluator artifacts."""
    case_ids = set(cases)
    if any(set(rows) - case_ids for rows in (*a.values(), *final.values(), labels, acquisition)):
        raise ValueError("evaluation inputs contain unregistered cases")
    lanes = {**a, **final}
    registration = []
    published_dev = []
    dispositions = []
    results: dict[str, dict[str, Any]] = {arm: {} for arm in ARMS}
    physical: dict[str, list[Mapping[str, Any]]] = {lane: [] for lane in _LANES}
    physical["C_acquisition"] = []
    for case_id, case in cases.items():
        ref = labels.get(case_id, {})
        label = ref.get("published", "unadjudicated")
        if label not in REFERENCES:
            raise ValueError(f"invalid published label on {case_id}")
        split = ref.get("split", "unknown")
        if split not in ("dev", "test_no_answer", "unknown"):
            raise ValueError(f"invalid corpus split on {case_id}")
        cluster = ref.get("cluster_id") or _policy_cluster(case["url"]) or case_id
        enroll = {"case_id": case_id, "cluster_id": cluster}

        row = {lane: lanes.get(lane, {}).get(case_id, {}) for lane in _LANES}
        refs = {arm: _answer(row[lane], evaluator=True) for arm, lane in _REFERENCE_LANES.items()}
        registration.append({**enroll, "reference": refs})
        if split == "dev":
            published_dev.append({**enroll, "reference": label})

        acquire = acquisition.get(case_id, {})
        gap_cost = _measured(acquire.get("A_gap_cost"))
        acquisition_cost = _measured(acquire.get("C_model_cost"))
        physical["C_acquisition"].append(acquisition_cost or (_ZERO_CALL_COST if acquire else {}))
        b_sources, c_sources = acquire.get("B_sources"), acquire.get("C_sources")
        dispositions.append(
            {
                **enroll,
                "split": split,
                "reference_by_arm": refs,
                "B_source_disposition": _reference_disposition(refs["A"], refs["B"]),
                "C_source_disposition": _reference_disposition(refs["A"], refs["C"]),
                "B_sources": b_sources,
                "C_sources": c_sources,
                "B_evidence_sha256": acquire.get("B_evidence_sha256"),
                "C_evidence_sha256": acquire.get("C_evidence_sha256"),
                "C_selection_failure": acquire.get("C_selection_failure"),
                "lane_status": {lane: _status(row[lane]) for lane in _LANES},
                "cited_sources": {
                    lane: (_evidence(row[lane]) or {}).get("source") for lane in _LANES
                },
            }
        )
        for lane in _LANES:
            lane_cost = _measured(row[lane].get("cost"))
            if (
                not row[lane]
                and acquire.get("C_selection_failure")
                and lane in ("C", "D", "referenceC")
            ):
                lane_cost = _ZERO_CALL_COST
            physical[lane].append(lane_cost)
        for arm in ARMS:
            terminal = row[arm]
            cost = physical[arm][-1]
            if arm in ("B", "C", "D"):
                cost = _combined_cost(cost, gap_cost)
                if arm in ("C", "D"):
                    cost = _combined_cost(cost, acquisition_cost)
                source_count = b_sources if arm == "B" else c_sources
                if source_count is not None:
                    cost = {**cost, "supplemental_sources": source_count}
            elif case_id in lanes.get(arm, {}):
                cost = {**cost, "supplemental_sources": 0}
            if terminal or cost:
                results[arm][case_id] = {
                    "outcome": _answer(terminal),
                    "grounded": _overlap(terminal, row[_REFERENCE_LANES[arm]]),
                    "cost": cost,
                }

    dev_ids = {case["case_id"] for case in published_dev}
    report = {
        "format": "roadmap-full-evaluation-v1",
        "score": score_roadmap_comparison(registration, results),
        "published_dev_score": score_roadmap_comparison(
            published_dev,
            {
                arm: {case_id: item for case_id, item in rows.items() if case_id in dev_ids}
                for arm, rows in results.items()
            },
        ),
        "split_counts": dict(Counter(item["split"] for item in dispositions)),
        "source_dispositions": {
            arm: dict(Counter(item[f"{arm}_source_disposition"] for item in dispositions))
            for arm in ("B", "C")
        },
        "physical_cost_by_lane": {
            lane: _physical_lane_cost(rows) for lane, rows in physical.items()
        },
        "cases": dispositions,
    }
    out = Path(root)
    evaluation_path = out / "evaluation.json"
    seal(evaluation_path, report)
    markdown_path = out / "report.md"
    content = _report(report).encode()
    with NamedTemporaryFile(dir=out) as stream:
        stream.write(content)
        stream.flush()
        try:
            os.link(stream.name, markdown_path)
        except FileExistsError:
            if markdown_path.is_symlink() or markdown_path.read_bytes() != content:
                raise ValueError(f"frozen report changed: {markdown_path}") from None
    if evaluation_path.read_bytes() != canonical(report):
        raise ValueError(f"frozen evaluation changed: {evaluation_path}")
    return report
