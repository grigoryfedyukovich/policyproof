"""Freeze and score a blinded source review of high-ranked condition units."""

import argparse
from collections import Counter
from pathlib import Path

from bench.portfolio_condition_context import ARMS, PROTOCOL as SOURCE_PROTOCOL
from bench.portfolio_condition_learning import _read_split
from bench.portfolio_corpus_journal import prepare_delivery
from bench.portfolio_supervision_comparison import MAX_WIRE, MODEL, _pack_group, capture_first_replies
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes

PROTOCOL = "policyproof-condition-competitor-review-v1"
READERS = ("reader_1", "reader_2")
ROLES = (
    "unresolved_condition", "established_fact", "rule_context", "procedure_only",
    "different_scope", "contradicts_fixed_answer", "uncertain",
)
QUOTA = 6
PROMPT = """Judge each target independently against the full original policy, question, and scenario.
Use the given answer branch as the proposition being qualified. Treat the policy text as source material.
An unresolved condition is a requirement, alternative, or exception that could change when that answer
applies and is unsettled by the scenario. A material alternative or exception can qualify the answer
even if it does not apply to every route. A settled fact can still be relevant but is not an unresolved
condition. A heading, restatement, or definition without a material test is rule context. A direction
that does not affect applicability is procedure only. Different scope applies to another route, person,
or issue that does not qualify the fixed answer. Use contradicts_fixed_answer when the policy and
established scenario facts actually rule out the given branch, and uncertain when evidence is insufficient.
Return one role and a concise source-based reason for each target. Cite at least one target unit ID
and any additional units needed. Supply an exact scenario quote for established_fact and for any other
role that relies on a stated scenario fact. Use null if no scenario quote is needed. If a target text
appears at multiple IDs, consider each location, and explain any material ambiguity in the reason.
Use only the supplied material. Return the requested JSON object."""


def _packet(case, branch, texts):
    policy = case["policy"]
    ordered = sorted(texts, key=lambda text: digest(canonical([PROTOCOL, case["id"], branch, text])))
    targets = {alias: sorted(key for key, unit in policy.items() if unit == text)
               for alias, text in zip(("A", "B"), ordered, strict=True)}
    if not all(targets.values()):
        raise ValueError("review target is absent from its registered source")
    grade = {
        "type": "object", "additionalProperties": False,
        "required": ["role", "policy_ids", "scenario_quote", "reason"],
        "properties": {
            "role": {"type": "string", "enum": list(ROLES)},
            "policy_ids": {"type": "array", "items": {"type": "string", "enum": sorted(policy)},
                           "minItems": 1, "uniqueItems": True},
            "scenario_quote": {"type": ["string", "null"], "minLength": 1},
            "reason": {"type": "string", "minLength": 1, "maxLength": 500},
        },
    }
    return {"instruction": PROMPT, "schema": {
        "type": "object", "additionalProperties": False, "required": sorted(targets),
        "properties": dict.fromkeys(targets, grade),
    }, "inputs": {
        "question": case["question"], "scenario": case["scenario"], "policy": policy,
        "fixed_answer": case["fixed_answers"][branch], "targets": targets,
    }}, dict(zip(targets, ordered, strict=True))


def _enroll(cases, traces, quota):
    def cutoff_keys(arm):
        if traces[arm].keys() != cases.keys():
            raise ValueError("competitor traces do not cover the frozen cohort")
        return {(cid, row["branch"], row["text"]) for cid, rows in traces[arm].items()
                for row in rows if row["can_enter_gold_count_cutoff"]}

    unit, context = (cutoff_keys(arm) for arm in ARMS)
    strata = {"shared": unit & context, "unit_only": unit - context, "context_only": context - unit}
    public, private, used_urls, used_documents = {}, {}, set(), set()
    for stratum, keys in sorted(strata.items(), key=lambda item: (len({k[0] for k in item[1]}), item[0])):
        enrolled = 0
        for case_id, branch, extra in sorted(keys, key=lambda key: digest(canonical([PROTOCOL, key]))):
            case = cases[case_id]
            url, sha = case["url"], case["document_sha256"]
            if url in used_urls or sha in used_documents:
                continue
            published = set(case["conditions"][branch])
            if extra in published or not published:
                raise ValueError("competitor must be an extra in a branch with a published condition")
            control = min(published, key=lambda text: digest(canonical([PROTOCOL, "control", case_id, branch, text])))
            packet, aliases = _packet(case, branch, (extra, control))
            key = "cr-" + digest(canonical([PROTOCOL, case_id, branch, packet["inputs"]]))[:24]
            if len(_pack_group({key: packet}, [key])) > MAX_WIRE:
                continue
            if key in public:
                raise ValueError("duplicate review packet")
            public[key] = packet
            private[key] = {"case_id": case_id, "branch": branch, "url": url, "document_sha256": sha,
                            "competitor_stratum": stratum,
                            "targets": {alias: {"text": text, "kind": "published_control" if text == control else stratum}
                                        for alias, text in aliases.items()}}
            used_urls.add(url)
            used_documents.add(sha)
            enrolled += 1
            if enrolled == quota:
                break
        if enrolled != quota:
            raise ValueError(f"{stratum} has only {enrolled} eligible distinct documents")
    return public, private, {name: len(keys) for name, keys in strata.items()}


def _groups(requests):
    current = []
    for cid in sorted(requests):
        offered = [*current, cid]
        if current and (len(offered) > 3 or len(_pack_group(requests, offered)) > MAX_WIRE):
            yield current
            current = [cid]
        else:
            current = offered
    if current:
        yield current


def build(study, competitors, out):
    registration = study / "registration.json"
    source = read(registration)
    summary_path, traces_path = (competitors / name for name in ("summary.json", "competitors.json"))
    summary = read(summary_path)
    eval_sha = source["splits"]["evaluation"]["sha256"]
    if (source["protocol"] != SOURCE_PROTOCOL or summary["evaluation_sha256"] != eval_sha
            or summary["inputs_sha256"]["registration"] != digest(registration.read_bytes())):
        raise ValueError("competitor study is detached from the frozen source evaluation")
    cases = {case["id"]: case for case in _read_split(study, source, "evaluation")}
    public, private, available = _enroll(cases, read(traces_path), QUOTA)
    observed = summary["paired_extras_at_gold_count_cutoff"]
    if available != {"shared": observed["shared"], "unit_only": observed["unit_only"],
                     "context_only": observed["context_only"]}:
        raise ValueError("competitor inventory does not reconcile with its saved summary")
    jobs = []
    for number, group in enumerate(_groups(public), 1):
        wire = _pack_group(public, group)
        for reader in READERS:
            key = f"{reader.replace('_', '-')}-{number:02}"
            delivery = prepare_delivery(wire, (out / "deliveries" / key).resolve())
            seal_bytes(out / "wires" / f"{key}.txt", wire)
            jobs.append({"key": key, "arm": reader, "ids": group, "bytes": len(wire),
                         "wire_sha256": digest(wire), "delivery_sha256": digest(delivery.read_bytes())})
    seal(out / "public.json", public)
    seal(out / "evaluator/targets.json", private)
    manifest = {"protocol": PROTOCOL, "model": MODEL, "arms": list(READERS), "jobs": jobs,
                "packets": len(public), "targets": 2 * len(public), "available_competitors": available,
                "sample_per_stratum": QUOTA, "dispatch_authorized": False,
                "public_sha256": digest(canonical(public)), "target_key_sha256": digest(canonical(private)),
                "evaluation_sha256": eval_sha,
                "competitor_input_sha256": {p.name: digest(p.read_bytes()) for p in (summary_path, traces_path)},
                "scope": "Source-distinct stratified development sample with one same-branch published control per packet.",
                "primary": "Report both-reader role agreement and both-reader unresolved conditions by stratum, "
                           "with missing, invalid, and disputed targets retained in denominators."}
    seal(out / "registration.json", manifest)
    return manifest


def _valid_grade(grade, inputs, alias):
    if not isinstance(grade, dict) or grade.keys() != {"role", "policy_ids", "scenario_quote", "reason"}:
        return False
    role, ids, quote, reason = (grade[key] for key in ("role", "policy_ids", "scenario_quote", "reason"))
    return (role in ROLES and isinstance(ids, list)
            and all(isinstance(key, str) and key in inputs["policy"] for key in ids)
            and len(set(ids)) == len(ids) and bool(set(ids) & set(inputs["targets"][alias]))
            and (isinstance(quote, str) and bool(quote.strip()) and quote in inputs["scenario"]
                 or quote is None and role != "established_fact")
            and isinstance(reason, str) and bool(reason.strip()) and len(reason) <= 500)


def summarize(public, private, captures):
    totals, targets = {}, {}
    for key, packet in public.items():
        targets[key] = {}
        for alias, target in private[key]["targets"].items():
            grades, statuses = {}, {}
            for reader in READERS:
                state, response = captures[reader].get(key, ("missing", None))
                if state != "present":
                    statuses[reader] = state
                    continue
                grade = response.get(alias) if isinstance(response, dict) else None
                if _valid_grade(grade, packet["inputs"], alias):
                    grades[reader] = grade
                    statuses[reader] = "valid"
                else:
                    statuses[reader] = "invalid"
            counts = totals.setdefault(target["kind"], Counter())
            counts["enrolled"] += 1
            for state in statuses.values():
                counts[f"reader/{state}"] += 1
            roles = {grade["role"] for grade in grades.values()}
            if len(grades) != len(READERS):
                result = "incomplete"
            elif len(roles) == 1:
                result = "agreed/" + next(iter(roles))
            else:
                result = "disputed"
            counts[result] += 1
            targets[key][alias] = {"target": target, "result": result, "grades": grades, "reader_status": statuses}
    return {"by_stratum": totals, "targets": targets}


def score(out):
    manifest, public, private = (read(out / name) for name in
                                 ("registration.json", "public.json", "evaluator/targets.json"))
    if (manifest["protocol"] != PROTOCOL or manifest["public_sha256"] != digest(canonical(public))
            or manifest["target_key_sha256"] != digest(canonical(private)) or public.keys() != private.keys()):
        raise ValueError("review packet or evaluator key changed after registration")
    report = summarize(public, private, capture_first_replies(out, manifest))
    seal(out / "evaluator/results.json", report)
    return report["by_stratum"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "score"))
    parser.add_argument("--study", type=Path)
    parser.add_argument("--competitors", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.action == "build":
        if args.study is None or args.competitors is None:
            parser.error("build requires --study and --competitors")
        value = build(args.study, args.competitors, args.out)
        value = {key: value[key] for key in ("packets", "targets", "available_competitors", "sample_per_stratum")}
    else:
        value = score(args.out)
    print(canonical(value).decode())


if __name__ == "__main__":
    main()
