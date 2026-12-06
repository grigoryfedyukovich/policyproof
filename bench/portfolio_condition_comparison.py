"""Measure condition selection with published answer branches fixed in both arms."""

import argparse
import json
from collections import Counter
from pathlib import Path

from bench.conditionalqa_contract import annotations, track
from bench.portfolio_case_records import INSTRUCTION
from bench.portfolio_condition_groups import groups as source_groups
from bench.portfolio_corpus_journal import prepare_delivery
from bench.portfolio_supervision_comparison import (
    ARMS, MAX_WIRE, MODEL, PROTOCOL as PARENT_PROTOCOL, _digest_doc, _pack_group, _paired_groups, _units,
    capture_first_replies, choose_example, conditioned_examples,
)
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes

PROTOCOL = "policyproof-fixed-answer-conditions-v1"
GROUP_ARMS = ("plain_source", "grouped_source")
BRANCH_ARMS = ("branch_lists", "unit_assignments")
PROMPT = """Select the source conditions attached to each given answer branch.
The answer texts are fixed. Use the evaluation case's question, reported scenario,
and policy to determine which policy conditions are necessary for each branch and
are not already established. Scope each condition to its branch. Omit irrelevant
or already established conditions. Return only policy-unit IDs from the evaluation
case. An unconditional branch has an empty list. The training example illustrates
the task. Never use its policy or facts as evidence for the evaluation case.
Return the schema object only."""
GROUP_PROMPT = PROMPT + """
If evaluation_case has condition_groups, use the original lead-in, heading and
list members to interpret each unit in context. List cues reflect explicit
wording. An adjacent conditional paragraph is shown by location. Assess whether
it actually applies before selecting its units. Return policy-unit IDs only."""
BRANCH_PROMPT = """Select original policy conditions for the fixed answers.
Read the question and scenario before choosing. For each fixed answer branch,
identify conditions that apply to that branch and are not already established.
Distinguish prerequisites and exceptions for that branch from rules for the
opposite answer. A condition that genuinely applies to both may be included for
both. A branch can have no remaining conditions. Use only the supplied policy
unit IDs. The answer texts are fixed. Return the schema object only."""


def _slots(branches):
    return {f"b{index}": answer for index, (answer, _) in enumerate(branches, 1)}


def _schema(slots, policy):
    conditions = {slot: {"type": "array", "uniqueItems": True,
                         "items": {"type": "string", "enum": sorted(policy)}} for slot in slots}
    return {"type": "object", "additionalProperties": False, "required": ["condition_ids_by_branch"],
            "properties": {"condition_ids_by_branch": {"type": "object", "additionalProperties": False,
                          "required": list(slots), "properties": conditions}}}


def _parent_requests(parent, manifest):
    results = {arm: {} for arm in manifest["arms"]}
    for job in manifest["jobs"]:
        raw = (parent / "wires" / f"{job['key']}.txt").read_bytes()
        if digest(raw) != job["wire_sha256"]:
            raise ValueError("parent requests differ from the frozen comparison")
        frame = json.loads(raw.removeprefix(INSTRUCTION))
        for row in frame["rows"]:
            cid, request = row["id"], row["request"]
            group = results[job["arm"]]
            if cid in group or cid not in job["ids"]:
                raise ValueError("parent wire identity mismatch")
            group[cid] = request | {k: frame[k + "s"][request[k]["$ref"]] for k in ("instruction", "schema")}
    return results


def _fixed_case(pinned_case, reference, example, demonstration_branches):
    fixed = _slots(reference)
    if len({answer.strip().casefold() for answer in fixed.values()}) != len(fixed):
        raise ValueError("fixed answers must distinguish their branch slots in this cohort")
    shown = pinned_case | {"fixed_answers": fixed}
    conditions = dict(zip(fixed, (c for _, c in reference), strict=True))
    catalog = pinned_case["policy"]
    if any(condition not in catalog.values() for branch in conditions.values() for condition in branch):
        raise ValueError("published condition has no unit in the supplied document")
    common = example | {"fixed_answers": {
        f"b{n}": branch["answer"] for n, branch in enumerate(demonstration_branches, 1)
    }}
    treatment = {"condition_ids_by_branch": {
        f"b{n}": branch["condition_ids"] for n, branch in enumerate(demonstration_branches, 1)
    }}
    schema = _schema(fixed, catalog)
    offers = {arm: {"instruction": PROMPT, "schema": schema, "inputs": {
        "evaluation_case": shown,
        "training_example": common | {"published_conditions": treatment} if arm == ARMS[1] else common,
    }} for arm in ARMS}
    return shown, conditions, offers


def build(parent, out):
    registration = read(parent / "registration.json")
    if registration["protocol"] != PARENT_PROTOCOL:
        raise ValueError("expected the published-supervision comparison")
    cohort, original_labels = (read(parent / path) for path in ("public.json", "evaluator/labels.json"))
    if (digest(canonical(cohort)) != registration["public_sha256"]
            or digest(canonical(original_labels)) != registration["labels_sha256"]):
        raise ValueError("parent cohort changed")
    parents = _parent_requests(parent, registration)
    if any(rows.keys() != cohort.keys() for rows in parents.values()):
        raise ValueError("parent wire enrollment does not match the frozen cohort")
    inputs, answers = {}, {}
    requests = {arm: {} for arm in ARMS}
    for cid, label in original_labels.items():
        if label["track"] != "conditional_binary":
            continue
        pinned_case = cohort[cid]
        before, after = (parents[arm][cid]["inputs"] for arm in ARMS)
        example = after["training_example"]
        annotations = example["annotation"]["branches"]
        unlabelled = {k: v for k, v in example.items() if k != "annotation"}
        if before != {"evaluation_case": pinned_case, "training_example": unlabelled} or after["evaluation_case"] != pinned_case:
            raise ValueError("parent arms differ on evidence")
        reference = label["published"]["answers"]
        inputs[cid], conditions, offers = _fixed_case(pinned_case, reference, unlabelled, annotations)
        answers[cid] = {"index_id": label["index_id"], "branch_conditions": conditions}
        for arm in ARMS:
            requests[arm][cid] = offers[arm]
        if len(_pack_group(requests[ARMS[1]], [cid])) > MAX_WIRE:
            raise ValueError("fixed-answer packet exceeds delivery envelope")
    return _freeze(out, inputs, answers, requests, {
        "parent_registration_sha256": digest((parent / "registration.json").read_bytes()),
        "scope": "Previously exposed real development cases with evaluation and example answers provided in both arms.",
    })


def _freeze(out, inputs, answers, requests, provenance, *, arms=ARMS,
            treatment=("training_example", "published_conditions")):
    before, after = arms
    if treatment is None:
        # For different output formats, reserve against the larger request
        # for each case and check both exact wires when freezing.
        longer = {cid: max((requests[a][cid] for a in arms), key=lambda req: len(canonical(req)))
                  for cid in inputs}
        groups = _paired_groups(longer)
    else:
        container, field = treatment
        groups = _paired_groups(requests[after])
    for cid in inputs:
        annotated = requests[after][cid]
        treatment_inputs = annotated["inputs"]
        if treatment is None:
            if treatment_inputs != requests[before][cid]["inputs"]:
                raise ValueError("the branch comparison must have identical inputs")
            continue
        plain = {k: v for k, v in treatment_inputs[container].items() if k != field}
        if (annotated | {"inputs": treatment_inputs | {container: plain}}) != requests[before][cid]:
            raise ValueError(f"{field} must be the sole prompt difference")
    jobs = []
    for arm in arms:
        for i, ids in enumerate(groups, 1):
            key = f"conditions-{arm}-{i:02}"
            wire = _pack_group(requests[arm], ids)
            if len(wire) > MAX_WIRE:
                raise ValueError("fixed-answer packet exceeds the delivery envelope")
            manifest = prepare_delivery(wire, (out / "deliveries" / key).resolve())
            seal_bytes(out / "wires" / f"{key}.txt", wire)
            jobs.append({"key": key, "arm": arm, "ids": ids, "members": {cid: [cid] for cid in ids},
                         "wire_sha256": digest(wire), "bytes": len(wire),
                         "delivery_sha256": digest(manifest.read_bytes())})
    seal(out / "public.json", inputs)
    seal(out / "evaluator/labels.json", answers)
    study = {"protocol": PROTOCOL, "model": MODEL, "enrollment": len(inputs), "jobs": jobs,
             "arms": list(arms), "retry_limit": 0,
             "public_sha256": digest(canonical(inputs)), "labels_sha256": digest(canonical(answers)),
             "primary": "Exact condition sets across all fixed branches of each question.",
             "secondary": "Shared, added and omitted original source units by fixed branch.",
             "dispatch_authorized": False} | provenance
    seal(out / "registration.json", study)
    return study


def _assignment_schema(fixed, policy):
    assignment = {"type": "object", "additionalProperties": False, "required": ["unit_id", "branch_ids"],
                  "properties": {"unit_id": {"type": "string", "enum": sorted(policy)},
                                 "branch_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                                                "items": {"type": "string", "enum": sorted(fixed)}}}}
    return {"type": "object", "additionalProperties": False, "required": ["assignments"],
            "properties": {"assignments": {"type": "array", "items": assignment}}}


def branch_study(corpus, out):
    """Use every source-backed distinct YES/NO pair on the exposed dev split."""
    dev_path, docs_path = (corpus / name for name in ("dev.json", "documents.json"))
    documents = {row["url"]: row for row in read(docs_path)}
    public, gold = {}, {}
    requests = {arm: {} for arm in BRANCH_ARMS}
    for row in read(dev_path):
        if track(row) != "conditional_binary":
            continue
        branches = annotations(row)["answers"]
        if len(branches) != 2 or {answer.casefold() for answer, _ in branches} != {"yes", "no"}:
            continue
        catalog = _units(documents[row["url"]]["contents"])
        if any(unit not in catalog.values() for _, conditions in branches for unit in conditions):
            continue
        fixed = _slots(branches)
        packet = {"policy": catalog, "question": row["question"], "scenario": row["scenario"],
                  "fixed_answers": fixed}
        cid = "s-" + digest(canonical(["fixed-answer-branch-study-v1", row["id"], packet]))[:24]
        if cid in public:
            raise ValueError("duplicate branch study identity")
        public[cid] = packet
        gold[cid] = {"index_id": row["id"], "url": row["url"],
                     "document_sha256": _digest_doc(documents[row["url"]]),
                     "branch_conditions": dict(zip(fixed, (c for _, c in branches), strict=True))}
        requests[BRANCH_ARMS[0]][cid] = {
            "instruction": BRANCH_PROMPT + "\nReturn a separate list of condition IDs for each branch.",
            "schema": _schema(fixed, catalog), "inputs": packet,
        }
        requests[BRANCH_ARMS[1]][cid] = {
            "instruction": BRANCH_PROMPT + "\nFor each selected policy unit, assign the branch IDs it qualifies. "
                           "List each unit once. Leave a unit out when it qualifies neither branch.",
            "schema": _assignment_schema(fixed, catalog), "inputs": packet,
        }
    if not public:
        raise ValueError("no grounded YES/NO paired-branch cases")
    if len({row["document_sha256"] for row in gold.values()}) != len(gold):
        raise ValueError("branch study needs one case per document")
    return _freeze(out, public, gold, requests, {
        "study": "fixed_answer_branch_assignment",
        "scope": "Previously exposed development cases with both original answer branches supplied.",
        "response_encodings": {BRANCH_ARMS[0]: "branch_lists", BRANCH_ARMS[1]: "unit_assignments"},
        "secondary": "Shared, added, omitted and wrong-branch original source units.",
        "source_sha256": {path.name: digest(path.read_bytes()) for path in (dev_path, docs_path)},
    }, arms=BRANCH_ARMS, treatment=None)


def grouping_study(parent, out):
    """Compare a structural index on the same exposed fixed-answer cases."""
    prior = read(parent / "registration.json")
    public, labels = (read(parent / name) for name in ("public.json", "evaluator/labels.json"))
    if (prior["protocol"] != PROTOCOL or prior["arms"] != list(ARMS)
            or digest(canonical(public)) != prior["public_sha256"]
            or digest(canonical(labels)) != prior["labels_sha256"]):
        raise ValueError("grouping study requires the frozen plain-condition replication")
    plain = _parent_requests(parent, prior)[ARMS[0]]
    if plain.keys() != public.keys():
        raise ValueError("grouping study cannot change the evaluation enrollment")
    requests = {arm: {} for arm in GROUP_ARMS}
    metadata = {}
    for cid, case in public.items():
        previous = plain[cid]
        if previous["instruction"] != PROMPT or previous["inputs"]["evaluation_case"] != case:
            raise ValueError("grouping study cannot change source evidence or answers")
        data = previous["inputs"]
        index = source_groups(case["policy"])
        metadata[cid] = index
        requests[GROUP_ARMS[0]][cid] = previous | {"instruction": GROUP_PROMPT}
        requests[GROUP_ARMS[1]][cid] = previous | {"instruction": GROUP_PROMPT, "inputs":
            data | {"evaluation_case": case | {"condition_groups": index}}}
    seal(out / "grouping-index.json", metadata)
    return _freeze(out, public, labels, requests, {
        "parent_registration_sha256": digest((parent / "registration.json").read_bytes()),
        "replication_strata": prior["replication_strata"],
        "intervention": "Original-source heading, lead-in and list index added to the evaluation case.",
        "scope": "Exposed document cohort with identical fixed answers and unlabeled demonstration exposure in both arms.",
    }, arms=GROUP_ARMS, treatment=("evaluation_case", "condition_groups"))


def _band(condition_count):
    if condition_count == 1:
        return "one"
    if condition_count <= 3:
        return "two_or_three"
    return "four_or_more"


def replicate(corpus, supervision, parent, out):
    """Freeze document-disjoint dev cases without consulting prior candidate outcomes."""
    registration = read(parent / "registration.json")
    past = read(parent / "evaluator/labels.json")
    if registration["protocol"] != PARENT_PROTOCOL or digest(canonical(past)) != registration["labels_sha256"]:
        raise ValueError("prior document inventory differs from its registration")
    dev, docs, examples = conditioned_examples(corpus, supervision)
    prior_urls = {label["url"] for label in past.values()}
    prior_shas = {label["document_sha256"] for label in past.values()}
    used_urls, used_shas = set(prior_urls), set(prior_shas)
    ordered = sorted(dev, key=lambda row: digest(canonical([PROTOCOL, "replication-v1", row["id"]])))
    inputs, answers, retrieval = {}, {}, {}
    requests = {arm: {} for arm in ARMS}
    design = {"one": 4, "four_or_more": 4, "two_or_three": 4}
    for band, quota in design.items():
        selected = 0
        for row in ordered:
            url = row["url"]
            sha = _digest_doc(docs[url])
            if url in used_urls or sha in used_shas or track(row) != "conditional_binary":
                continue
            reference = annotations(row)["answers"]
            if (_band(sum(len(set(c)) for _, c in reference)) != band
                    or len({a.strip().casefold() for a, _ in reference}) != len(reference)):
                continue
            catalog = _units(docs[url]["contents"])
            if any(condition not in catalog.values() for _, branch in reference for condition in branch):
                continue
            pinned = {"policy": catalog, "scenario": row["scenario"], "question": row["question"]}
            example_id, (example_record, _, (example, annotation)) = choose_example(row, examples)
            shown, gold, offers = _fixed_case(pinned, reference, example, annotation["branches"])
            cid = "s-" + digest(canonical([PROTOCOL, "replication-v1", row["id"], pinned]))[:24]
            if len(_pack_group({cid: offers[ARMS[1]]}, [cid])) > MAX_WIRE:
                continue
            if cid in inputs:
                raise ValueError("replication identity collision")
            inputs[cid] = shown
            answers[cid] = {"index_id": row["id"], "branch_conditions": gold, "condition_count_band": band,
                            "url": url, "document_sha256": sha}
            retrieval[cid] = {"example_id": example_id, "url": example_record["url"],
                              "document_sha256": _digest_doc(docs[example_record["url"]])}
            for arm in ARMS:
                requests[arm][cid] = offers[arm]
            used_urls.add(url)
            used_shas.add(sha)
            selected += 1
            if selected == quota:
                break
        if selected != quota:
            raise ValueError(f"replication {band} stratum has only {selected} eligible documents")
    seal(out / "demonstration-sources.json", retrieval)
    return _freeze(out, inputs, answers, requests, {
        "parent_registration_sha256": digest((parent / "registration.json").read_bytes()),
        "supervision_manifest_sha256": digest((supervision / "manifest.json").read_bytes()),
        "replication_strata": design,
        "scope": "Different URLs and exact source contents than all 12 cases in the prior supervision cohort. "
                 "Historically exposed development cases; evaluation and example answers are supplied.",
    })


def _resolve(raw, policy, fixed):
    if not isinstance(raw, dict) or raw.keys() != {"condition_ids_by_branch"}:
        return None
    selected = raw["condition_ids_by_branch"]
    if not isinstance(selected, dict) or selected.keys() != fixed.keys():
        return None
    for ids in selected.values():
        if not isinstance(ids, list) or any(not isinstance(i, str) or i not in policy for i in ids):
            return None
        if len(ids) != len(set(ids)):
            return None
    return {branch: {policy[key] for key in ids} for branch, ids in selected.items()}


def _resolve_assignments(raw, policy, fixed):
    if not isinstance(raw, dict) or raw.keys() != {"assignments"} or not isinstance(raw["assignments"], list):
        return None
    selected, seen = {slot: set() for slot in fixed}, set()
    for assignment in raw["assignments"]:
        if not isinstance(assignment, dict) or assignment.keys() != {"unit_id", "branch_ids"}:
            return None
        unit, slots = assignment["unit_id"], assignment["branch_ids"]
        if (not isinstance(unit, str) or unit not in policy or unit in seen
                or not isinstance(slots, list) or not slots
                or any(not isinstance(slot, str) or slot not in fixed for slot in slots)
                or len(slots) != len(set(slots))):
            return None
        seen.add(unit)
        for slot in slots:
            selected[slot].add(policy[unit])
    return selected


def condition_differences(selected, reference):
    return {key: {"shared": sorted(selected[key] & set(gold)), "added": sorted(selected[key] - set(gold)),
                  "omitted": sorted(set(gold) - selected[key])} for key, gold in reference.items()}


def wrong_branch_units(difference, reference):
    return {slot: sorted(set(values["added"]) & {c for other, gold in reference.items() if other != slot for c in gold})
            for slot, values in difference.items()}


def score(out):
    study = read(out / "registration.json")
    public, labels = (read(out / p) for p in ("public.json", "evaluator/labels.json"))
    if digest(canonical(public)) != study["public_sha256"] or digest(canonical(labels)) != study["labels_sha256"]:
        raise ValueError("frozen condition case or evaluator data differs")
    replies = capture_first_replies(out, study)
    arms = study["arms"]
    encodings = study.get("response_encodings", {})
    results, summary = {}, {}
    for arm, rows in replies.items():
        if rows.keys() != public.keys():
            raise ValueError("terminal conditions enrollment changed")
        statuses, conditions = Counter(), Counter()
        exact = 0
        failed_conditions = 0
        wrong_branch_count = 0
        resolve = {"branch_lists": _resolve, "unit_assignments": _resolve_assignments}[encodings.get(arm, "branch_lists")]
        for cid, (status, raw) in rows.items():
            record, gold = public[cid], labels[cid]["branch_conditions"]
            resolved = resolve(raw, record["policy"], record["fixed_answers"]) if status == "present" else None
            if status == "present":
                status = "valid" if resolved is not None else "invalid"
            statuses[status] += 1
            if resolved is None:
                failed_conditions += sum(len(set(items)) for items in gold.values())
                results.setdefault(cid, {})[arm] = {"status": status, "exact": False, "difference": None}
                continue
            difference = condition_differences(resolved, gold)
            local = Counter({key: sum(len(branch[key]) for branch in difference.values())
                             for key in ("shared", "added", "omitted")})
            conditions.update(local)
            correct = local["added"] == local["omitted"] == 0
            exact += correct
            results.setdefault(cid, {})[arm] = {"status": status, "exact": correct, "difference": difference}
            if encodings:
                leakage = wrong_branch_units(difference, gold)
                wrong_branch_count += sum(map(len, leakage.values()))
                results[cid][arm]["wrong_branch_units"] = leakage
        precision_denom = conditions["shared"] + conditions["added"]
        recall_denom = conditions["shared"] + conditions["omitted"] + failed_conditions
        summary[arm] = {"status": dict(statuses), "condition_counts_valid_replies": dict(conditions),
                        "unscored_reference_conditions": failed_conditions, "exact_cases": exact,
                        "precision": conditions["shared"] / precision_denom if precision_denom else None,
                        "enrolled_recall": conditions["shared"] / recall_denom}
        if encodings:
            summary[arm]["wrong_branch_units"] = wrong_branch_count
    changes, matched = Counter(), {arm: Counter() for arm in arms}
    for case in results.values():
        before, after = (case[arm]["exact"] for arm in arms)
        changes["gain" if before < after else "loss" if before > after else "same"] += 1
        if all(case[arm]["status"] == "valid" for arm in arms):
            for arm in arms:
                matched[arm]["valid_cases"] += 1
                matched[arm]["exact_cases"] += case[arm]["exact"]
                if encodings:
                    matched[arm]["wrong_branch_units"] += sum(map(len, case[arm]["wrong_branch_units"].values()))
                for branch in case[arm]["difference"].values():
                    matched[arm].update({key: len(v) for key, v in branch.items()})
    report = {"summary": {"enrolled": len(public), "arms": summary, "both_valid": matched,
                          "paired_exact_changes": changes}, "cases": results}
    if "replication_strata" in study:
        strata = {}
        for band in study["replication_strata"]:
            subset = [result for cid, result in results.items() if labels[cid]["condition_count_band"] == band]
            strata[band] = {"enrolled": len(subset), "arms": {
                arm: {"exact_cases": sum(row[arm]["exact"] for row in subset),
                      "valid_cases": sum(row[arm]["status"] == "valid" for row in subset)}
                for arm in arms
            }}
        report["summary"]["strata"] = strata
    seal(out / "paired-results.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "replicate", "group", "branch-study", "score"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--parent", type=Path)
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--supervision", type=Path)
    args = parser.parse_args()
    if args.action == "branch-study":
        if args.corpus is None:
            parser.error("--corpus is required for branch-study")
        result = branch_study(args.corpus, args.out)
    elif args.action == "replicate":
        if args.parent is None or args.corpus is None or args.supervision is None:
            parser.error("--parent, --corpus and --supervision are required for replicate")
        result = replicate(args.corpus, args.supervision, args.parent, args.out)
    elif args.action in {"build", "group"}:
        if args.parent is None:
            parser.error("--parent is required for build")
        result = (grouping_study if args.action == "group" else build)(args.parent, args.out)
    else:
        result = score(args.out)["summary"]
    print(canonical(result).decode())


if __name__ == "__main__":
    main()
