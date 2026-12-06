"""Document-disjoint supervised source-unit selection for fixed answer branches."""

import argparse
from collections import Counter
from math import exp, fsum
from pathlib import Path
from random import Random
import re

from bench.portfolio_condition_comparison import _slots, condition_differences, wrong_branch_units
from bench.portfolio_condition_groups import _visible
from bench.portfolio_supervision_comparison import _digest_doc, _terms, _units
from bench.roadmap_full_inputs import canonical, digest, read, seal

PROTOCOL = "policyproof-condition-learning-v1"
SPLITS = ("training", "calibration", "evaluation")
ARMS = ("lexical", "supervised")
SEED = 527
EPOCHS = 5
QUANTILES = (0, .5, .65, .75, .8, .85, .9, .93, .95, .97, .98, .99, .995, 1)
_TAG = re.compile(r"^\s*<(li|p|h[1-6])\b", re.I)
_CUES = {"conditional": r"\b(?:if|when|where)\b", "exception": r"\b(?:unless|except)\b",
         "obligation": r"\b(?:must|required|need to)\b", "prohibition": r"\b(?:cannot|can’t|must not)\b",
         "reference": r"\b(?:see|contact|find out|read more)\b", "number": r"\d",
         "alternative": r"\b(?:one of|either|otherwise)\b"}
CUES = {key: re.compile(value, re.I) for key, value in _CUES.items()}


def prepare(supervision, reserved, study_histories, out):
    rows_path = supervision / "train-conditioned.json"
    docs_path = supervision / "train-documents.json"
    examples, docs = read(rows_path), read(docs_path)
    blocked_rows = read(reserved)
    blocked_urls = {row["url"] for row in blocked_rows}
    blocked_hashes = {row["document_sha256"] for row in blocked_rows}
    seen_example_hashes = set()
    seen_example_urls = set()
    for path in study_histories:
        for item in read(path).values():
            seen_example_urls.add(item["url"])
            seen_example_hashes.add(item["document_sha256"])
    eligible = []
    for row in examples:
        url, sha = row["url"], row["document_sha256"]
        if url in blocked_urls or sha in blocked_hashes:
            continue
        raw = row["annotation"]["answers"]
        labels = {answer.strip().casefold() for answer, _ in raw}
        if labels - {"yes", "no"} or len(labels) != len(raw) or not any(c for _, c in raw):
            continue
        doc = docs[url]
        if _digest_doc(doc) != sha:
            raise ValueError("training source document hash differs from the supervision export")
        catalog = _units(doc["contents"])
        if any(condition not in catalog.values() or not _visible(condition)
               for _, conditions in raw for condition in conditions):
            continue
        slots = _slots(raw)
        reference = {slot: sorted(set(conditions)) for slot, (_, conditions) in zip(slots, raw, strict=True)}
        eligible.append({
            "id": row["id"], "url": url, "document_sha256": sha, "question": row["question"],
            "scenario": row["scenario"], "policy": catalog, "fixed_answers": slots, "conditions": reference,
            "band": "one" if sum(map(len, reference.values())) == 1 else "multiple",
        })
    if len({row["id"] for row in eligible}) != len(eligible):
        raise ValueError("duplicate eligible annotation ID")
    groups = {}
    held_urls, held_hashes = set(), set()
    for split in ("evaluation", "calibration"):
        ordered = sorted(eligible, key=lambda row: digest(canonical([PROTOCOL, split, row["id"]])))
        chosen = []
        for band in ("one", "multiple"):
            count = 0
            for row in ordered:
                url, sha = row["url"], row["document_sha256"]
                if (row["band"] != band or url in held_urls or sha in held_hashes
                        or url in seen_example_urls or sha in seen_example_hashes):
                    continue
                chosen.append(row)
                held_urls.add(url)
                held_hashes.add(sha)
                count += 1
                if count == 16:
                    break
            if count != 16:
                raise ValueError(f"{split} {band} stratum only has {count} eligible documents")
        groups[split] = chosen
    groups["training"] = [row for row in eligible if row["url"] not in held_urls
                          and row["document_sha256"] not in held_hashes]
    if not groups["training"]:
        raise ValueError("no training documents remain after reserving calibration and evaluation")
    items = {}
    for split in SPLITS:
        data, location = groups[split], Path(split) / "cases.json"
        seal(out / location, data)
        items[split] = {"sha256": digest(canonical(data)), "cases": len(data),
                        "documents": len({r["document_sha256"] for r in data}),
                        "bands": Counter(r["band"] for r in data), "path": str(location)}
    for i, left in enumerate(SPLITS):
        for right in SPLITS[i + 1:]:
            for key in ("id", "url", "document_sha256"):
                if {r[key] for r in groups[left]} & {r[key] for r in groups[right]}:
                    raise ValueError(f"{left} and {right} overlap by {key}")
    manifest = {"protocol": PROTOCOL, "splits": items,
                "inputs": {str(p): digest(p.read_bytes()) for p in (rows_path, docs_path, reserved, *study_histories)},
                "seed": SEED, "epochs": EPOCHS, "scope": "Fixed-answer published condition selection. Original train-split "
                  "documents reserved for calibration and evaluation; earlier exposure outside checked histories is unknown.",
                "model": "class-weighted sparse logistic regression",
                "baseline": "question and scenario lexical overlap",
                "primary": "Exact published condition sets across fixed branches, after calibration-only thresholds.",
                "previous_role_study_documents_excluded": len(blocked_hashes)}
    seal(out / "registration.json", manifest)
    return manifest


def _read_split(out, manifest, role):
    item = manifest["splits"][role]
    rows = read(out / item["path"])
    if digest(canonical(rows)) != item["sha256"]:
        raise ValueError("frozen cases differ from registration")
    return rows


def candidates(case):
    query, scenario = (_terms(case[name]) for name in ("question", "scenario"))
    policy = case["policy"]
    seen, heading_terms = set(), set()
    for unit in sorted(policy, key=lambda unit_id: int(unit_id[1:])):
        original = policy[unit]
        body, tag_match = _visible(original), _TAG.match(original)
        if not body:
            continue
        tag = tag_match[1].casefold() if tag_match else "other"
        words = _terms(body)
        if tag.startswith("h"):
            heading_terms = words
        if original in seen:
            continue
        seen.add(original)
        q_match, s_match = len(words & query), len(words & scenario)
        length = max(1, len(words))
        q_overlap, s_overlap = q_match / length, s_match / length
        lexical = 2 * q_match / max(1, len(query)) + s_match / max(1, len(scenario))
        features = {"bias": 1.0, "tag=" + tag: 1.0, "query_overlap": q_overlap,
                    "scenario_overlap": s_overlap, "heading_overlap": len(heading_terms & query) / max(1, len(query)),
                    "early_unit": float(int(unit[1:]) <= 15),
                    "length": min(len(body) / 300, 1)}
        features.update({f"cue={key}": 1.0 for key, pattern in CUES.items() if pattern.search(body)})
        features.update({f"term={word}": 1.0 for word in sorted(words)[:40]})
        for slot, answer in case["fixed_answers"].items():
            yield slot, original, features | {"answer=" + answer.strip().casefold(): 1.0}, lexical


def _dot(weights, features):
    return fsum(weights.get(key, 0.0) * value for key, value in features.items())


def train(cases, *, vectorize=candidates):
    entries = []
    for case in cases:
        expected = {slot: set(units) for slot, units in case["conditions"].items()}
        entries.extend((features, text in expected[slot]) for slot, text, features, _ in vectorize(case))
    positives = sum(label for _, label in entries)
    if not 0 < positives < len(entries):
        raise ValueError("training requires both annotated and unannotated units")
    positive_weight = min(12, (len(entries) - positives) / positives)
    rng = Random(SEED)
    weights = {}
    for epoch in range(EPOCHS):
        rng.shuffle(entries)
        rate = .05 / (1 + .25 * epoch)
        for features, label in entries:
            logit = max(-35, min(35, _dot(weights, features)))
            probability = 1 / (1 + exp(-logit))
            step = rate * (label - probability) * (positive_weight if label else 1)
            for key, value in features.items():
                weights[key] = weights.get(key, 0.0) + step * value
    return weights, {"candidate_branch_units": len(entries), "published_positive_units": positives,
                     "positive_weight": positive_weight}


def _rank(case, weights):
    result = {arm: [] for arm in ARMS}
    for slot, text, features, lexical in candidates(case):
        result["lexical"].append((slot, text, lexical))
        result["supervised"].append((slot, text, _dot(weights, features)))
    return result


def _measure(cases, rankings, arm, threshold):
    totals, records = Counter(), {}
    for case, ranked in zip(cases, rankings, strict=True):
        selected = {slot: set() for slot in case["fixed_answers"]}
        for slot, text, value in ranked[arm]:
            if value >= threshold:
                selected[slot].add(text)
        difference = condition_differences(selected, case["conditions"])
        wrong = wrong_branch_units(difference, case["conditions"])
        counts = Counter({field: sum(len(d[field]) for d in difference.values())
                          for field in ("shared", "added", "omitted")})
        counts["exact"] = int(counts["added"] == counts["omitted"] == 0)
        counts["wrong_branch"] = sum(map(len, wrong.values()))
        totals.update(counts)
        records[case["id"]] = {"exact": bool(counts["exact"]), "difference": difference, "wrong_branch": wrong}
    tp, fp, fn = (totals[key] for key in ("shared", "added", "omitted"))
    return {"counts": dict(totals), "exact_cases": totals["exact"], "enrolled": len(cases),
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn), "condition_f1": 2 * tp / (2 * tp + fp + fn)}, records


def _calibrate(cases, rankings, arm):
    scores = sorted({value for row in rankings for _, _, value in row[arm]})
    if not scores:
        raise ValueError("no candidates for calibration")
    choices = {scores[int(q * (len(scores) - 1))] for q in QUANTILES}
    choices.add(scores[-1] + 1)
    best, result = None, None
    for threshold in sorted(choices):
        counts, _ = _measure(cases, rankings, arm, threshold)
        key = counts["exact_cases"], counts["condition_f1"], -counts["counts"]["added"], threshold
        if best is None or key > best:
            best, result = key, {"threshold": threshold, "calibration": counts}
    return result


def fit(out):
    manifest = read(out / "registration.json")
    if manifest["protocol"] != PROTOCOL:
        raise ValueError("unexpected supervised study protocol")
    training, calibration = (_read_split(out, manifest, role) for role in ("training", "calibration"))
    weights, dimensions = train(training)
    ranks = [_rank(case, weights) for case in calibration]
    thresholds = {arm: _calibrate(calibration, ranks, arm) for arm in ARMS}
    model = {"registration_sha256": digest((out / "registration.json").read_bytes()),
             "training": dimensions, "weights": weights, "arms": thresholds}
    seal(out / "fit.json", model)
    return {"training": dimensions, "feature_count": len(weights), "arms": thresholds}


def evaluate(out):
    manifest = read(out / "registration.json")
    model = read(out / "fit.json")
    if manifest["protocol"] != PROTOCOL or digest((out / "registration.json").read_bytes()) != model["registration_sha256"]:
        raise ValueError("fit does not match the frozen study")
    cases = _read_split(out, manifest, "evaluation")
    rankings = [_rank(case, model["weights"]) for case in cases]
    summary, rows = {}, {}
    for arm in ARMS:
        summary[arm], rows[arm] = _measure(cases, rankings, arm, model["arms"][arm]["threshold"])
    transitions = Counter()
    for case in cases:
        cid = case["id"]
        baseline, learned = (rows[arm][cid]["exact"] for arm in ARMS)
        transitions["gain" if learned > baseline else "loss" if learned < baseline else "same"] += 1
    report = {"summary": summary, "paired_exact_changes": transitions, "cases": rows,
              "evaluator_sha256": manifest["splits"]["evaluation"]["sha256"]}
    seal(out / "results.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "fit", "evaluate"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--supervision", type=Path)
    parser.add_argument("--reserved", type=Path)
    parser.add_argument("--history", action="append", type=Path, default=[])
    args = parser.parse_args()
    if args.action == "prepare":
        if args.supervision is None or args.reserved is None:
            parser.error("--supervision and --reserved are required for preparation")
        result = prepare(args.supervision, args.reserved, args.history, args.out)
    elif args.action == "fit":
        result = fit(args.out)
    else:
        report = evaluate(args.out)
        result = {key: report[key] for key in ("summary", "paired_exact_changes")}
    print(canonical(result).decode())


if __name__ == "__main__":
    main()
