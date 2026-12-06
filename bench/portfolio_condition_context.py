"""Train matched condition selectors with and without local source context."""

import argparse
from collections import Counter
from pathlib import Path

from bench.portfolio_condition_groups import _tag, _visible, groups
from bench.portfolio_condition_learning import (
    CUES, EPOCHS, PROTOCOL as SOURCE_PROTOCOL, SEED, SPLITS, _calibrate, _dot, _read_split, train,
)
from bench.portfolio_condition_ranking import branch_features, compare_rankings
from bench.portfolio_supervision_comparison import _terms
from bench.roadmap_full_inputs import canonical, digest, read, seal

PROTOCOL = "policyproof-condition-context-v1"
ARMS = ("unit_features", "source_context")


def _document_context(case):
    policy = case["policy"]
    question, scenario = (_terms(case[name]) for name in ("question", "scenario"))
    group_for = {}
    for group in groups(policy):
        lead = group.get("lead_in_id")
        if lead:
            group_for[lead] = group
        for member in group["member_ids"]:
            group_for[member] = group
    headings, contexts = [], {}
    for unit in sorted(policy, key=lambda key: int(key[1:])):
        original = policy[unit]
        tag = _tag(original)
        if tag and tag.startswith("h"):
            level = int(tag[1])
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, unit))
        group = group_for.get(unit, {})
        lead = group.get("lead_in_id")
        parent = _visible(policy[lead]) if lead and lead != unit else ""
        titles = " ".join(_visible(policy[key]) for _, key in headings if key != unit)
        features = {
            "structure/list_member": float(unit in group.get("member_ids", []) and tag == "li"),
            "structure/lead_in": float(lead == unit),
            "structure/has_lead_in": float(bool(parent)),
            "structure/exception": float(unit in group.get("exception_wording_ids", [])),
            "structure/adjacent_conditional": float("adjacent_conditional_id" in group),
            "structure/section_depth": len(headings) / 6,
        }
        if cue := group.get("list_cue"):
            features["structure/list_cue=" + cue] = 1.0
        for name, value in (("heading", titles), ("lead", parent)):
            words = _terms(value)
            features[f"{name}/question_overlap"] = len(words & question) / max(1, len(question))
            features[f"{name}/scenario_overlap"] = len(words & scenario) / max(1, len(scenario))
            features.update({f"{name}/term={word}": 1.0 for word in sorted(words)[:40]})
            features.update({f"{name}/cue={key}": 1.0 for key, pattern in CUES.items() if pattern.search(value)})
        # The published metric identifies one exact unit string. Preserve the
        # strongest feature value across its locations without multiplying it.
        observed = contexts.setdefault(original, {})
        for key, value in features.items():
            observed[key] = max(observed.get(key, 0.0), value)
    return contexts


def context_features(case):
    context = _document_context(case)
    for slot, text, ordinary, lexical in branch_features(case):
        additions = {key: value for key, value in context[text].items() if value}
        answer = case["fixed_answers"][slot].strip().casefold()
        by_branch = {f"{answer}/{key}": value for key, value in additions.items()}
        yield slot, text, ordinary | additions | by_branch, lexical


def prepare(parent, out, histories=()):
    src_manifest = parent / "registration.json"
    previous = read(src_manifest)
    if previous["protocol"] != SOURCE_PROTOCOL:
        raise ValueError("expected the frozen condition-learning corpus")
    old_train, calibration, old_eval = (_read_split(parent, previous, split) for split in SPLITS)
    known_urls, known_hashes = set(), set()
    for source in histories:
        for demo in read(source).values():
            known_urls.add(demo["url"])
            known_hashes.add(demo["document_sha256"])
    old_eval_urls = {row["url"] for row in (*old_eval, *calibration)}
    old_eval_hashes = {row["document_sha256"] for row in (*old_eval, *calibration)}
    held_out, held_urls, held_hashes = [], set(), set()
    order = sorted(old_train, key=lambda row: digest(canonical([PROTOCOL, "new-evaluation", row["id"]])))
    for band in ("one", "multiple"):
        selected = 0
        for row in order:
            url, sha = row["url"], row["document_sha256"]
            if (row["band"] != band or url in held_urls or sha in held_hashes or url in known_urls
                    or sha in known_hashes or url in old_eval_urls or sha in old_eval_hashes):
                continue
            held_out.append(row)
            held_urls.add(url)
            held_hashes.add(sha)
            selected += 1
            if selected == 16:
                break
        if selected != 16:
            raise ValueError(f"{band}: only {selected} eligible evaluation documents")
    training = [row for row in old_train if row["url"] not in held_urls and row["document_sha256"] not in held_hashes]
    splits = dict(zip(SPLITS, (training, calibration, held_out), strict=True))
    for i, left in enumerate(SPLITS):
        for right in SPLITS[i + 1:]:
            for key in ("id", "url", "document_sha256"):
                if {row[key] for row in splits[left]} & {row[key] for row in splits[right]}:
                    raise ValueError(f"{left} and {right} overlap by {key}")
    inventory = {}
    for split, rows in splits.items():
        rel = Path(split) / "cases.json"
        seal(out / rel, rows)
        inventory[split] = {"sha256": digest(canonical(rows)), "path": str(rel), "cases": len(rows),
                            "documents": len({row["document_sha256"] for row in rows}),
                            "bands": Counter(row["band"] for row in rows)}
    manifest = {"protocol": PROTOCOL, "arms": list(ARMS), "splits": inventory,
                "source_registration_sha256": digest(src_manifest.read_bytes()),
                "demonstration_sha256": {str(path): digest(path.read_bytes()) for path in histories},
                "seed": SEED, "epochs": EPOCHS, "objective": "Matched class-weighted pointwise logistic regression",
                "intervention": "Heading and lead-in context, list cues, and branch interactions on identical source units.",
                "scope": "New scored cohort from former training documents, withheld entirely from both fresh fits. "
                         "No prior weights reused. Earlier exposure outside checked studies is unknown.",
                "primary": "Exact published condition recovery at thresholds chosen on calibration only.",
                "secondary": "Condition overlap, within-branch ordering, and exact-threshold separability."}
    seal(out / "registration.json", manifest)
    return manifest


def _vectors():
    return {ARMS[0]: branch_features, ARMS[1]: context_features}


def _rank(case, weights):
    return {arm: [(slot, text, _dot(weights[arm], features)) for slot, text, features, _ in vectorize(case)]
            for arm, vectorize in _vectors().items()}


def fit(out):
    study = read(out / "registration.json")
    if study["protocol"] != PROTOCOL:
        raise ValueError("unexpected source-context protocol")
    training, calibration = (_read_split(out, study, split) for split in SPLITS[:2])
    weights, metadata = {}, {}
    for arm, vectorize in _vectors().items():
        weights[arm], metadata[arm] = train(training, vectorize=vectorize)
        metadata[arm]["feature_count"] = len(weights[arm])
    ranks = [_rank(case, weights) for case in calibration]
    thresholds = {arm: _calibrate(calibration, ranks, arm) for arm in ARMS}
    model = {"registration_sha256": digest((out / "registration.json").read_bytes()),
             "training": metadata, "weights": weights, "arms": thresholds}
    seal(out / "fit.json", model)
    return {"training": metadata, "arms": thresholds}


def evaluate(out):
    study = read(out / "registration.json")
    model = read(out / "fit.json")
    if (study["protocol"] != PROTOCOL
            or digest((out / "registration.json").read_bytes()) != model["registration_sha256"]):
        raise ValueError("trained model does not match this comparison")
    cases = _read_split(out, study, "evaluation")
    rankings = [_rank(case, model["weights"]) for case in cases]
    report = compare_rankings(cases, rankings, model["arms"], ARMS, study["splits"]["evaluation"]["sha256"])
    seal(out / "results.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "fit", "evaluate"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--parent", type=Path)
    parser.add_argument("--history", type=Path, action="append", default=[])
    args = parser.parse_args()
    if args.action == "prepare":
        if args.parent is None:
            parser.error("prepare requires --parent")
        value = prepare(args.parent, args.out, args.history)
    elif args.action == "fit":
        value = fit(args.out)
    else:
        result = evaluate(args.out)
        value = {key: result[key] for key in ("summary", "paired_exact_changes")}
    print(canonical(value).decode())


if __name__ == "__main__":
    main()
