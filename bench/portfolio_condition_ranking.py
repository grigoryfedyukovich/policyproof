"""Compare pointwise and within-branch pairwise learning on frozen condition data."""

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter
from math import exp, fsum
from pathlib import Path
from random import Random

from bench.portfolio_condition_learning import (
    EPOCHS, PROTOCOL as SOURCE_PROTOCOL, SEED, _calibrate, _dot, _measure, _read_split, candidates, train,
)
from bench.roadmap_full_inputs import canonical, digest, read, seal

PROTOCOL = "policyproof-condition-ranking-v1"
ARMS = ("pointwise", "pairwise")
LEXICAL_NEGATIVES = 2
MODEL_NEGATIVES = 2


def branch_features(case):
    """Append answer-polarity interactions shared by both trained arms."""
    for slot, text, common, lexical in candidates(case):
        answer = case["fixed_answers"][slot].strip().casefold()
        interactions = {f"{answer}/{key}": value for key, value in common.items()
                        if key != "bias" and not key.startswith("answer=")}
        yield slot, text, common | interactions, lexical


def training_branches(cases):
    queues = []
    for case in cases:
        gold = {slot: set(items) for slot, items in case["conditions"].items()}
        grouped = {slot: ([], []) for slot in case["fixed_answers"]}
        for slot, text, features, lexical in branch_features(case):
            positive, negative = grouped[slot]
            if text in gold[slot]:
                positive.append(features)
            else:
                negative.append((features, lexical))
        for slot, (positive, negative) in grouped.items():
            if len(positive) != len(gold[slot]):
                raise ValueError("training branch omitted a published condition")
            if positive and negative:
                queues.append((positive, negative))
    return queues


def _negative_indices(negative, weights):
    ids = range(len(negative))
    lexical = sorted(ids, key=lambda i: (-negative[i][1], i))[:LEXICAL_NEGATIVES]
    harder = sorted((i for i in ids if i not in lexical),
                    key=lambda i: (-_dot(weights, negative[i][0]), i))[:MODEL_NEGATIVES]
    return lexical + harder


def train_pairwise(cases):
    branches = training_branches(cases)
    if not branches:
        raise ValueError("pairwise training needs a branch with positive and negative units")
    rng, weights, updates = Random(SEED), {}, 0
    for epoch in range(EPOCHS):
        rng.shuffle(branches)
        rate = .05 / (1 + .25 * epoch)
        for positives, negatives in branches:
            competitors = _negative_indices(negatives, weights)
            for positive in positives:
                for index in competitors:
                    negative, _ = negatives[index]
                    features = positive.copy()
                    for name, value in negative.items():
                        features[name] = features.get(name, 0.0) - value
                    difference = max(-35, min(35, _dot(weights, features)))
                    multiplier = rate / (1 + exp(difference))
                    for name, value in features.items():
                        if value:
                            weights[name] = weights.get(name, 0.0) + multiplier * value
                    updates += 1
    return weights, {"eligible_branches": len(branches), "pair_updates": updates,
                     "positive_units": sum(len(positive) for positive, _ in branches)}


def _rank(case, weights):
    result = {arm: [] for arm in ARMS}
    for slot, text, features, _ in branch_features(case):
        for arm in ARMS:
            result[arm].append((slot, text, _dot(weights[arm], features)))
    return result


def _rank_metrics(case, ranking):
    positives, negatives = {}, {}
    for slot, text, score in ranking:
        target = positives if text in case["conditions"][slot] else negatives
        target.setdefault(slot, []).append(score)
    comparisons, coverage = [], []
    for slot, published in case["conditions"].items():
        pos, neg = positives.get(slot, []), sorted(negatives.get(slot, []))
        if len(pos) != len(published):
            raise ValueError("ranking omitted an annotated unit")
        if pos and neg:
            wins = fsum((bisect_left(neg, score) + bisect_right(neg, score)) / 2 for score in pos)
            comparisons.append(wins / (len(pos) * len(neg)))
        if pos:
            k = len(pos)
            boundary = sorted([*pos, *neg], reverse=True)[k - 1]
            higher = sum(value > boundary for value in (*pos, *neg))
            tied = sum(value == boundary for value in (*pos, *neg))
            matched = sum(value > boundary for value in pos) + sum(value == boundary for value in pos) * (k - higher) / tied
            coverage.append(matched / k)
    all_pos = [score for values in positives.values() for score in values]
    all_neg = [score for values in negatives.values() for score in values]
    separated = bool(all_pos) and (not all_neg or min(all_pos) > max(all_neg))
    return {"branch_auc": comparisons, "recall_at_gold_count": coverage,
            "exact_threshold_exists": separated}


def prepare(parent, out):
    registration = parent / "registration.json"
    source = read(registration)
    if source["protocol"] != SOURCE_PROTOCOL:
        raise ValueError("expected the frozen condition-selection experiment")
    for item in source["splits"].values():
        if digest((parent / item["path"]).read_bytes()) != item["sha256"]:
            raise ValueError("the source split has changed")
    study = {"protocol": PROTOCOL, "dataset_dir": str(parent.resolve()),
             "dataset_registration_sha256": digest(registration.read_bytes()), "splits": source["splits"],
             "seed": SEED, "epochs": EPOCHS, "arms": list(ARMS),
             "negatives_per_positive": {"lexical": LEXICAL_NEGATIVES, "highest_current_score": MODEL_NEGATIVES},
             "features": "Identical source features and fixed-answer polarity interactions in both arms.",
             "primary": "Exact condition sets at thresholds learned on calibration only.",
             "secondary": "Within-branch rank AUC, recall at the known condition count, and threshold separability.",
             "scope": "Paired development comparison on the same evaluation documents already examined in the ranking audit."}
    seal(out / "registration.json", study)
    return study


def _source(out):
    study = read(out / "registration.json")
    path = Path(study["dataset_dir"])
    registration = path / "registration.json"
    if study["protocol"] != PROTOCOL or digest(registration.read_bytes()) != study["dataset_registration_sha256"]:
        raise ValueError("the comparison is detached from its frozen dataset")
    return path, read(registration)


def fit(out):
    path, source = _source(out)
    train_set, calibration = (_read_split(path, source, split) for split in ("training", "calibration"))
    pointwise, point_metadata = train(train_set, vectorize=branch_features)
    pairwise, pair_metadata = train_pairwise(train_set)
    weights = dict(zip(ARMS, (pointwise, pairwise), strict=True))
    ranked = [_rank(case, weights) for case in calibration]
    thresholds = {arm: _calibrate(calibration, ranked, arm) for arm in ARMS}
    model = {"registration_sha256": digest((out / "registration.json").read_bytes()),
             "weights": weights, "arms": thresholds, "training": {ARMS[0]: point_metadata, ARMS[1]: pair_metadata}}
    seal(out / "fit.json", model)
    return {"arms": thresholds, "training": model["training"]}


def compare_rankings(cases, rankings, thresholds, arms, evaluator_sha256):
    """Apply fixed thresholds and record paired ranking and selection outcomes."""
    summary, results = {}, {}
    for arm in arms:
        threshold = thresholds[arm]["threshold"]
        scores, records = _measure(cases, rankings, arm, threshold)
        diagnostic = [_rank_metrics(case, ranked[arm]) for case, ranked in zip(cases, rankings, strict=True)]
        for case, metrics in zip(cases, diagnostic, strict=True):
            records[case["id"]]["ranking"] = metrics
        auc = [x for case in diagnostic for x in case["branch_auc"]]
        recall = [x for case in diagnostic for x in case["recall_at_gold_count"]]
        summary[arm] = scores | {"branch_macro_auc": fsum(auc) / len(auc) if auc else None,
                                 "auc_branches": len(auc), "mean_recall_at_gold_count": fsum(recall) / len(recall),
                                 "cases_with_separating_threshold": sum(x["exact_threshold_exists"] for x in diagnostic)}
        results[arm] = records
    changes = Counter()
    for row in cases:
        before, after = (results[arm][row["id"]]["exact"] for arm in arms)
        changes["gain" if after > before else "loss" if after < before else "same"] += 1
    return {"summary": summary, "paired_exact_changes": changes, "cases": results,
            "evaluator_sha256": evaluator_sha256}


def evaluate(out):
    path, source = _source(out)
    model = read(out / "fit.json")
    if digest((out / "registration.json").read_bytes()) != model["registration_sha256"]:
        raise ValueError("fit does not match this comparison")
    cases = _read_split(path, source, "evaluation")
    rankings = [_rank(case, model["weights"]) for case in cases]
    report = compare_rankings(cases, rankings, model["arms"], ARMS, source["splits"]["evaluation"]["sha256"])
    seal(out / "results.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "fit", "evaluate"))
    parser.add_argument("--parent", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "prepare":
        if args.parent is None:
            parser.error("prepare requires --parent")
        result = prepare(args.parent, args.out)
    elif args.action == "fit":
        result = fit(args.out)
    else:
        report = evaluate(args.out)
        result = {key: report[key] for key in ("summary", "paired_exact_changes")}
    print(canonical(result).decode())


if __name__ == "__main__":
    main()
