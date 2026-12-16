"""Blinded source review and post-freeze scoring for the initial comparison."""

from __future__ import annotations

from collections import Counter

from bench.direct_score import unconditional
from bench.fresh_grounded_campaign import _canonical, _sha
from bench.portfolio_case_records import parse_records

ASSESSMENT_INSTRUCTION = (
    "Judge each anonymous answer independently against the supplied complete policy and reported "
    "scenario. Assess source support for the stated polarity and every material qualification. "
    "Assess whether it answers the original whole question, including its subject, scope and "
    "conditions. Missing evidence is not evidence of absence. Use yes or no for a determinate "
    "finding and unclear for insufficient evidence to decide. Briefly explain which source "
    "passage or missing fact controls the judgment. Do not guess the author or use external sources."
)
ASSESSMENT_SCHEMA = {
    "type": "object",
    "required": ["supported", "adequate", "reason"],
    "additionalProperties": False,
    "properties": {
        "supported": {"enum": ["yes", "no", "unclear"]},
        "adequate": {"enum": ["yes", "no", "unclear"]},
        "reason": {"type": "string", "minLength": 1},
    },
}


def assessment_packets(
    public: dict, rows: list[dict], registration: str, wire
) -> tuple[dict, dict]:
    by_case = {cid: [] for cid in public}
    for row in rows:
        if row["state"] == "answer":
            by_case[row["case"]].append(row)
    jobs, payloads = {}, {}
    for cid, answers in by_case.items():
        if not answers:
            continue
        for judge in (1, 2):
            key = f"judge{judge}-{cid}"
            ordered = sorted(
                answers, key=lambda r: _sha(_canonical([registration, judge, r["slot"]]))
            )
            members = {f"a{i}": row["slot"] for i, row in enumerate(ordered, 1)}
            # The mapping and reviewer identity stay with the operator.
            raw = wire(
                public[cid],
                [
                    {"id": anon, "content": row["surface"]}
                    for anon, row in zip(members, ordered, strict=True)
                ],
            )
            payloads[key] = raw
            jobs[key] = {"case": cid, "judge": judge, "wire_sha256": _sha(raw), "members": members}
    return {"order": list(jobs), "jobs": jobs}, payloads


def assess(members: dict, raw: bytes | None, failure: str | None) -> dict:
    if failure or raw is None:
        return {anon: {"status": failure or "missing_response"} for anon in members}
    judgments = {}
    parsed = parse_records(members, raw)
    for item in parsed["cases"]:
        status = item["status"]
        if status != "present":
            judgments[item["id"]] = {"status": status}
            continue
        response = item["row"]["response"]
        if (
            set(response) != set(ASSESSMENT_SCHEMA["required"])
            or any(
                response[key] not in ("yes", "no", "unclear") for key in ("supported", "adequate")
            )
            or not isinstance(response["reason"], str)
            or not response["reason"].strip()
        ):
            judgments[item["id"]] = {"status": "rejected_judgment"}
        else:
            judgments[item["id"]] = {"status": "valid", **response}
    return judgments


def _paired(before: dict, after: dict) -> dict:
    correct, wrong = {"TP", "TN"}, {"FP", "FN"}
    transitions, changes = Counter(), {}
    for cid, left in before.items():
        right = after[cid]
        a, b = left["category"], right["category"]
        transitions[a + "->" + b] += 1
        changes[cid] = {
            "from": a,
            "to": b,
            "correct_gain": a not in correct and b in correct,
            "correct_loss": a in correct and b not in correct,
            "newly_wrong": a not in wrong and b in wrong,
            "preserved_answer": left["answer"] in ("yes", "no")
            and left["answer"] == right["answer"],
        }
    totals = {
        key: sum(row[key] for row in changes.values())
        for key in (
            "correct_gain",
            "correct_loss",
            "newly_wrong",
            "preserved_answer",
        )
    }
    return totals | {"transitions": dict(transitions), "cases": changes}


def _agreement(votes: list[dict], dimension: str) -> str:
    if len(votes) != 2 or any(vote["status"] != "valid" for vote in votes):
        return "missing_or_unusable"
    a, b = (vote[dimension] for vote in votes)
    if a != b:
        return "disagreement"
    return "unclear" if a == "unclear" else a


def score(rows: list[dict], reviews: dict, review_jobs: dict, annotations: dict) -> dict:
    cohort = {row["case"] for row in rows}
    private = {cid: annotations[cid] for cid in sorted(cohort)}
    by_group: dict = {}
    index: dict = {}
    for number in (1, 2):
        for method in ("formal", "direct"):
            key = f"r{number}-{method}"
            members = [row for row in rows if row["round"] == number and row["method"] == method]
            if len(members) != len(cohort) or {r["case"] for r in members} != cohort:
                raise ValueError("Each arm and round must cover the same complete cohort")
            projected = {
                row["case"]: {
                    "answer": row["answer"],
                    "status": "ERROR" if row["state"] == "failure" else "RESULT",
                }
                for row in members
            }
            aggregate, separate = unconditional(projected, private)
            if separate or aggregate["items"] != len(cohort):
                raise ValueError("Annotations do not score the entire unconditional Boolean cohort")
            scored = aggregate.pop("rows")
            for row in scored:
                if row["category"] == "ERROR":
                    row["category"] = "FAILURE"
            aggregate["counts"] = {
                category: sum(r["category"] == category for r in scored)
                for category in ("TP", "TN", "FP", "FN", "ABSTAIN", "FAILURE")
            }
            for counts in aggregate["by_gold_class"].values():
                if "ERROR" in counts:
                    counts["FAILURE"] = counts.pop("ERROR")
            index[key] = {r["id"]: r for r in scored}
            by_group[key] = aggregate | {
                "accuracy": aggregate["correct"] / len(cohort),
                "failures": dict(Counter(r["failure"] for r in members if r["failure"])),
                "solver_status": dict(
                    Counter(r["solver"]["status"] for r in members if "solver" in r)
                ),
                "solver_scope": dict(
                    Counter(r["solver"]["basis"] or "unavailable" for r in members if "solver" in r)
                ),
                "global_findings": dict(
                    Counter(
                        r["solver"]["global_finding"] or "unavailable"
                        for r in members
                        if "solver" in r
                    )
                ),
                "query_component_findings": dict(
                    Counter(
                        r["solver"]["query_component_finding"] or "unavailable"
                        for r in members
                        if "solver" in r
                    )
                ),
                "rows": scored,
            }
    votes: dict = {}
    for key, job in review_jobs.items():
        for anon, slot in job["members"].items():
            cast = votes.setdefault(slot, {})
            if job["judge"] in cast:
                raise ValueError("Duplicate source judgment")
            cast[job["judge"]] = reviews[key][anon]
    substantive = {r["slot"] for r in rows if r["state"] == "answer"}
    if set(votes) != substantive or any(set(cast) != {1, 2} for cast in votes.values()):
        raise ValueError("Every substantive answer must have two explicit source judgment records")
    source_rows = {}
    for row in rows:
        slot = row["slot"]
        if slot not in votes:
            continue
        cast = list(votes[slot].values())
        source_rows[slot] = {
            "supported": _agreement(cast, "supported"),
            "adequate": _agreement(cast, "adequate"),
            "valid_judgments": sum(v["status"] == "valid" for v in cast),
        }
    for key, group in by_group.items():
        source = [r for slot, r in source_rows.items() if slot.startswith(key + "-")]
        group["source"] = {
            "substantive_answers": len(source),
            "supported": dict(Counter(r["supported"] for r in source)),
            "adequate": dict(Counter(r["adequate"] for r in source)),
            "jointly_supported_and_adequate": sum(
                r["supported"] == r["adequate"] == "yes" for r in source
            ),
        }
    rounds = {str(n): _paired(index[f"r{n}-direct"], index[f"r{n}-formal"]) for n in (1, 2)}
    repeat = {
        method: _paired(index[f"r1-{method}"], index[f"r2-{method}"])
        for method in ("formal", "direct")
    }
    gain = all(
        by_group[f"r{n}-formal"]["correct"] > by_group[f"r{n}-direct"]["correct"]
        and all(
            by_group[f"r{n}-formal"]["counts"][error] <= by_group[f"r{n}-direct"]["counts"][error]
            for error in ("FP", "FN")
        )
        for n in (1, 2)
    )
    return {
        "decision": "COMPLETE" if gain else "CLOSED_NO_GAIN",
        "repeatable_label_gain_without_error_increase": gain,
        "planned_generation_slots": 4 * len(cohort),
        "scored_groups": by_group,
        "formal_vs_direct": rounds,
        "repeat": repeat,
        "source": {
            "planned_requests": len(review_jobs),
            "planned_judgments": 2 * len(substantive),
            "usable_judgments": sum(r["valid_judgments"] for r in source_rows.values()),
            "rows": source_rows,
        },
    }
