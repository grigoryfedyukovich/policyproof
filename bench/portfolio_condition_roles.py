"""Compare raw condition nominations with a role filter on the same Luna replies."""

import argparse
from collections import Counter
from pathlib import Path

from bench.conditionalqa_contract import annotations, track
from bench.portfolio_condition_comparison import _slots, condition_differences, wrong_branch_units
from bench.portfolio_corpus_journal import prepare_delivery
from bench.portfolio_supervision_comparison import (
    MAX_WIRE, MODEL, _digest_doc, _pack_group, _paired_groups, _units, capture_first_replies,
)
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes

PROTOCOL = "policyproof-condition-roles-v1"
ARMS = ("raw_nominations", "role_filtered")
CAPTURE_ARM = "nominations"
ROLES = ("unresolved_condition", "reported_fact", "rule_context", "procedural_advice", "other_scope", "uncertain")
FILTERED = frozenset({"reported_fact", "rule_context", "procedural_advice", "other_scope"})
PROMPT = """Select conditions for the fixed answer branches, using the original
question, scenario, and policy. First nominate the policy units you would submit
as conditions for each branch. Do not add passages merely to demonstrate a role.
For each nominated unit and branch, label its actual role:
- unresolved_condition: an unresolved requirement or exception that can affect this branch
- reported_fact: its predicate is already stated in the scenario
- rule_context: it introduces, restates, or defines a rule without adding a requirement
- procedural_advice: it explains what to do without deciding applicability of this branch
- other_scope: it concerns a different answer, route, or question
- uncertain: you cannot safely distinguish its role
Use an exact scenario_quote for reported_fact. For all other roles set it to null.
When a unit contains an applicable unresolved requirement along with context or
advice, keep the unresolved requirement attached to this branch. Do not rewrite
the fixed answers. Return only the requested schema object."""


def _schema(policy, branches):
    decision = {"type": "object", "additionalProperties": False,
                "required": ["source_unit_id", "branch_id", "role", "scenario_quote"],
                "properties": {
                    "source_unit_id": {"type": "string", "enum": sorted(policy)},
                    "branch_id": {"type": "string", "enum": sorted(branches)},
                    "role": {"type": "string", "enum": list(ROLES)},
                    "scenario_quote": {"anyOf": [{"type": "string", "minLength": 1}, {"type": "null"}]},
                }}
    return {"type": "object", "additionalProperties": False, "required": ["nominations"],
            "properties": {"nominations": {"type": "array", "maxItems": 128, "items": decision}}}


def _enrollment(corpus, histories):
    files = {key: corpus / f"{key}.json" for key in ("train", "dev", "test_no_answer", "documents")}
    train, dev, test, documents = (read(path) for path in files.values())
    docs = {row["url"]: row for row in documents}
    if len(docs) != len(documents):
        raise ValueError("duplicate document URL")
    excluded_urls = {row["url"] for row in (*dev, *test)}
    excluded_hashes = {_digest_doc(docs[url]) for url in excluded_urls}
    demonstration_pins = {}
    for history in histories:
        path = history / "demonstration-sources.json"
        demonstrations = read(path)
        for example in demonstrations.values():
            url = example["url"]
            sha = _digest_doc(docs[url])
            if sha != example["document_sha256"]:
                raise ValueError("demonstration source has changed")
            excluded_urls.add(url)
            excluded_hashes.add(sha)
        demonstration_pins[str(path)] = digest(path.read_bytes())
    ordered = sorted(train, key=lambda row: digest(canonical([PROTOCOL, "reserve-for-evaluation", row["id"]])))
    source_pins = {path.name: digest(path.read_bytes()) for path in files.values()}
    return ordered, docs, excluded_urls, excluded_hashes, source_pins, demonstration_pins


def build(corpus, histories, out):
    order, docs, used_urls, used_hashes, sources, demonstrations = _enrollment(corpus, histories)
    inputs, gold, requests = {}, {}, {}
    quotas = {"both_conditioned": 4, "one_unconditional": 4}
    for band, quota in quotas.items():
        accepted = 0
        for row in order:
            url = row["url"]
            if url in used_urls or track(row) != "conditional_binary":
                continue
            doc = docs[url]
            sha = _digest_doc(doc)
            if sha in used_hashes:
                continue
            reference = annotations(row)["answers"]
            if (len(reference) != 2 or {a.strip().casefold() for a, _ in reference} != {"yes", "no"}
                    or not any(conditions for _, conditions in reference)):
                continue
            actual_band = "both_conditioned" if all(c for _, c in reference) else "one_unconditional"
            if actual_band != band:
                continue
            catalog = _units(doc["contents"])
            if any(unit not in catalog.values() for _, branch in reference for unit in branch):
                continue
            fixed = _slots(reference)
            visible = {"policy": catalog, "question": row["question"], "scenario": row["scenario"],
                       "fixed_answers": fixed}
            cid = "r-" + digest(canonical([PROTOCOL, row["id"], visible]))[:24]
            request = {"instruction": PROMPT, "schema": _schema(catalog, fixed), "inputs": visible}
            if len(_pack_group({cid: request}, [cid])) > MAX_WIRE:
                continue
            if cid in inputs:
                raise ValueError("duplicate role-study identity")
            inputs[cid], requests[cid] = visible, request
            gold[cid] = {"index_id": row["id"], "url": url, "document_sha256": sha, "band": band,
                         "branch_conditions": dict(zip(fixed, (values for _, values in reference), strict=True))}
            used_urls.add(url)
            used_hashes.add(sha)
            accepted += 1
            if accepted == quota:
                break
        if accepted != quota:
            raise ValueError(f"{band} stratum has only {accepted} eligible documents")
    jobs = []
    for n, ids in enumerate(_paired_groups(requests), 1):
        key = f"condition-roles-{n:02}"
        wire = _pack_group(requests, ids)
        delivery = prepare_delivery(wire, (out / "deliveries" / key).resolve())
        seal_bytes(out / "wires" / f"{key}.txt", wire)
        jobs.append({"key": key, "arm": CAPTURE_ARM, "ids": ids, "members": {cid: [cid] for cid in ids},
                     "bytes": len(wire), "wire_sha256": digest(wire), "delivery_sha256": digest(delivery.read_bytes())})
    seal(out / "public.json", inputs)
    seal(out / "evaluator/labels.json", gold)
    seal(out / "training-exclusions.json", [
        {k: row[k] for k in ("index_id", "url", "document_sha256")} for row in gold.values()
    ])
    experiment = {"protocol": PROTOCOL, "model": MODEL, "enrollment": len(inputs),
                  "arms": [CAPTURE_ARM], "scored_views": list(ARMS), "jobs": jobs, "retry_limit": 0,
                  "draws_per_case": 1, "strata": quotas,
                  "public_sha256": digest(canonical(inputs)), "labels_sha256": digest(canonical(gold)),
                  "corpus_sha256": sources, "demonstration_sha256": demonstrations,
                  "scope": "Original train-split documents reserved for evaluation. Disjoint by URL and "
                           "exact source content from dev, test and logged demonstrations. Earlier exposure outside "
                           "these records is unknown.",
                  "primary": "Exact published condition sets across fixed branches.",
                  "dispatch_authorized": False}
    seal(out / "registration.json", experiment)
    return experiment


def resolve(raw, packet):
    if not isinstance(raw, dict) or raw.keys() != {"nominations"} or not isinstance(raw["nominations"], list):
        return None
    if len(raw["nominations"]) > 128:
        return None
    policy, fixed, scenario = (packet[name] for name in ("policy", "fixed_answers", "scenario"))
    candidates, filtered, removed, diagnostics = {key: set() for key in fixed}, {key: set() for key in fixed}, {}, []
    seen = set()
    for item in raw["nominations"]:
        if not isinstance(item, dict) or item.keys() != {"source_unit_id", "branch_id", "role", "scenario_quote"}:
            return None
        unit, branch, role, quote = (item[key] for key in ("source_unit_id", "branch_id", "role", "scenario_quote"))
        if (not isinstance(unit, str) or unit not in policy or not isinstance(branch, str) or branch not in fixed
                or not isinstance(role, str) or role not in ROLES or (branch, unit) in seen):
            return None
        seen.add((branch, unit))
        candidates[branch].add(policy[unit])
        quote_bound = isinstance(quote, str) and bool(quote.strip()) and quote in scenario
        role_fields_valid = quote_bound if role == "reported_fact" else quote is None
        can_remove = role in FILTERED and role_fields_valid
        if can_remove:
            removed[branch, unit] = role
        else:
            filtered[branch].add(policy[unit])
            if not role_fields_valid:
                diagnostics.append({"branch": branch, "unit": unit, "role": role, "status": "role_evidence_mismatch"})
    # A duplicated text survives if another exact source-unit nomination keeps
    # it in this branch, matching the published metric's unit-text identity.
    effects = [{"branch": branch, "unit": unit, "role": role,
                "text": policy[unit], "removed_from_view": policy[unit] not in filtered[branch]}
               for (branch, unit), role in removed.items()]
    return candidates, filtered, effects, diagnostics


def score(out):
    study = read(out / "registration.json")
    inputs, labels = (read(out / file) for file in ("public.json", "evaluator/labels.json"))
    if (study["protocol"] != PROTOCOL or digest(canonical(inputs)) != study["public_sha256"]
            or digest(canonical(labels)) != study["labels_sha256"]):
        raise ValueError("condition-role registration changed")
    receipts = capture_first_replies(out, study)[CAPTURE_ARM]
    if receipts.keys() != inputs.keys() or labels.keys() != inputs.keys():
        raise ValueError("terminal enrollment differs from the registered cases")
    reports, states, changes, removals = {}, Counter(), Counter(), Counter()
    totals = {arm: Counter() for arm in ARMS}
    reference_count = 0
    for cid, (state, reply) in receipts.items():
        gold = labels[cid]["branch_conditions"]
        reference_count += sum(len(set(units)) for units in gold.values())
        result = resolve(reply, inputs[cid]) if state == "present" else None
        if result is None:
            states["invalid" if state == "present" else state] += 1
            reports[cid] = {"status": "invalid" if state == "present" else state}
            changes["no_valid_reply"] += 1
            continue
        states["valid"] += 1
        raw, filtered, dropped, flags = result
        marked = set()
        for row in dropped:
            text, branch = row["text"], row["branch"]
            row["published_condition"] = text in gold[branch]
            identity = branch, text
            if row["removed_from_view"] and identity not in marked:
                key = "published_condition" if row["published_condition"] else "extra_unit"
                removals[key] += 1
                marked.add(identity)
        report = {"status": "valid", "role_removals": dropped, "role_evidence_mismatches": flags, "views": {}}
        for arm, selected in zip(ARMS, (raw, filtered), strict=True):
            differences = condition_differences(selected, gold)
            wrong = wrong_branch_units(differences, gold)
            counts = Counter({key: sum(len(x[key]) for x in differences.values()) for key in ("shared", "added", "omitted")})
            exact = counts["added"] == counts["omitted"] == 0
            totals[arm].update(counts)
            totals[arm]["exact_cases"] += exact
            totals[arm]["wrong_branch_units"] += sum(map(len, wrong.values()))
            report["views"][arm] = {"exact": exact, "differences": differences, "wrong_branch_units": wrong}
        before, after = (report["views"][arm]["exact"] for arm in ARMS)
        changes["gain" if before < after else "loss" if before > after else "same"] += 1
        reports[cid] = report
    assert totals[ARMS[0]]["shared"] - totals[ARMS[1]]["shared"] == removals["published_condition"]
    assert totals[ARMS[0]]["added"] - totals[ARMS[1]]["added"] == removals["extra_unit"]
    summaries = {}
    for arm, counts in totals.items():
        offered = counts["shared"] + counts["added"]
        summaries[arm] = {"counts": dict(counts), "precision": counts["shared"] / offered if offered else None,
                          "recall": counts["shared"] / reference_count}
    report = {"summary": {"enrollment": len(inputs), "reference_conditions": reference_count,
              "capture": states, "views": summaries, "paired_exact_changes": changes,
              "removed_conditions": removals}, "cases": reports}
    seal(out / "paired-results.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "score"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--history", type=Path, action="append")
    args = parser.parse_args()
    if args.action == "build":
        if args.corpus is None or not args.history:
            parser.error("build requires --corpus and at least one --history")
        output = build(args.corpus, args.history, args.out)
    else:
        output = score(args.out)["summary"]
    print(canonical(output).decode())


if __name__ == "__main__":
    main()
