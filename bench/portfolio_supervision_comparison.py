"""Freeze a matched test of published answer-and-condition demonstrations."""

import argparse
import json
import re
from collections import Counter
from functools import cache
from itertools import combinations
from pathlib import Path

from bench.conditionalqa_contract import annotations, track
from bench.conditionalqa_metrics import METRICS, score_answers
from bench.portfolio_case_records import INSTRUCTION, parse_records
from bench.portfolio_corpus_journal import prepare_delivery
from bench.portfolio_corpus_planning import _wire
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes

PROTOCOL = "policyproof-published-supervision-v1"
ARMS = ("without_annotations", "with_annotations")
MODEL = "gpt-6-luna"
PRIMARY = "exact_answers_and_conditions"
METRIC_NAMES = (*METRICS, PRIMARY, "exact_answers")
MAX_WIRE = 46_000
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["branches"],
    "properties": {"branches": {"type": "array", "maxItems": 12, "items": {
        "type": "object", "additionalProperties": False, "required": ["answer", "condition_ids"],
        "properties": {"answer": {"type": "string", "minLength": 1},
                       "condition_ids": {"type": "array", "uniqueItems": True,
                                         "items": {"type": "string"}}}}}},
}
PROMPT = """Answer the evaluation question using only evaluation_case. Use the
training_example as a formatting and reasoning example, never as policy or case
evidence for evaluation_case. Its annotation field may be absent.
Return each distinct answer together with source conditions that need to remain
attached to that answer and are not established in the scenario. Use "yes" or "no"
for a binary answer. Otherwise copy the answer from the source as appropriate.
Separate alternative answers into distinct branches. Use exact condition_ids from
evaluation_case.policy, or an empty list for an unconditional answer. Return
branches: [] if no answer can be given from the source. Do not add commentary."""


def _index(rows, key):
    result = {row[key]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError(f"duplicate {key}")
    return result


def _terms(text):
    return {word for word in re.findall(r"[^\W\d_]+", text.casefold())
            if len(word) >= 4 and word not in {"that", "this", "with", "would", "from", "have", "will", "which"}}


def _query(row):
    return _terms(row["question"] + " " + row["scenario"])


def _digest_doc(document):
    return digest(canonical(document["contents"]))


def _units(contents):
    return {f"u{n:03}": text for n, text in enumerate(contents, 1)}


def _example(training, docs):
    label = training["annotation"]
    catalog = _units(docs[training["url"]]["contents"])
    gold_conditions = {c for _, conditions in label["answers"] for c in conditions}
    gold_evidence = set(label.get("evidences") or [])
    selected = {key: text for key, text in catalog.items() if text in gold_conditions or text in gold_evidence}
    if not gold_conditions <= set(selected.values()):
        return None
    condition_keys = {text: key for key, text in reversed(list(selected.items()))}
    annotation = {"branches": [{"answer": answer, "condition_ids": [condition_keys[c] for c in conditions]}
                               for answer, conditions in label["answers"]]}
    example = {"question": training["question"], "scenario": training["scenario"], "policy": selected}
    if len(canonical(example | {"annotation": annotation})) > 10_000:
        return None
    return example, annotation


def _pack_group(requests, ids):
    wire = _wire("conditional_answers", [{"id": cid, "request": requests[cid]} for cid in ids],
                 case_records=True).encode()
    framed = json.loads(wire.removeprefix(INSTRUCTION))
    for row in framed["rows"]:
        req = row["request"]
        restored = req | {key: framed[key + "s"][req[key]["$ref"]] for key in ("instruction", "schema")}
        if restored != requests[row["id"]]:
            raise ValueError("wire projection changed the request")
    return wire


def _paired_groups(requests):
    """Pack the longer arm first and reuse its groups for the shorter arm."""
    def fits(group):
        return len(_pack_group(requests, group)) <= MAX_WIRE

    groups, current = [], ()
    for cid in sorted(requests):
        offered = (*current, cid)
        if current and (len(offered) > 5 or not fits(offered)):
            groups.append(current)
            current = (cid,)
        else:
            current = offered
    groups.append(current)

    @cache
    def partition(ids, slots):
        if slots == 1:
            return (ids,) if len(ids) <= 5 and fits(ids) else None
        minimum = max(1, len(ids) - 5 * (slots - 1))
        maximum = min(5, len(ids) - slots + 1)
        for count in range(maximum, minimum - 1, -1):
            for rest in combinations(ids[1:], count - 1):
                first = (ids[0], *rest)
                if fits(first):
                    other = tuple(cid for cid in ids if cid not in first)
                    if found := partition(other, slots - 1):
                        return (first, *found)
        return None

    lower_bound = (len(requests) + 4) // 5
    for target in range(lower_bound, len(groups)):
        if better := partition(tuple(sorted(requests)), target):
            return better
    return groups


def conditioned_examples(corpus, supervision):
    """Load published train demonstrations with verified separation from dev."""
    inventory = read(supervision / "manifest.json")
    sources = {n: corpus / (n + ".json") for n in ("documents", "train", "dev", "test_no_answer")}
    if {p.name: digest(p.read_bytes()) for p in sources.values()} != inventory["source_sha256"]:
        raise ValueError("supervision manifest and the annotated corpus differ")
    docs = _index(read(sources["documents"]), "url")
    dev = read(sources["dev"])
    source_train = _index(read(sources["train"]), "id")
    dev_docs = {row["url"] for row in dev}
    dev_hashes = {_digest_doc(docs[url]) for url in dev_docs}
    examples = {}
    for row in read(supervision / "train-conditioned.json"):
        original = source_train[row["id"]]
        if (row["url"] in dev_docs or _digest_doc(docs[row["url"]]) in dev_hashes
                or any(row[k] != original[k] for k in ("url", "question", "scenario"))
                or row["annotation"] != annotations(original)):
            raise ValueError("training demonstration split or annotation mismatch")
        converted = _example(row, docs)
        if converted is not None:
            examples[row["id"]] = (row, _query(row), converted)
    return dev, docs, examples


def choose_example(row, examples):
    query = _query(row)

    def rank(example_id):
        _, terms, _ = examples[example_id]
        return (-len(terms & query), len(terms - query), digest(canonical([PROTOCOL, "example", example_id])))

    example_id = min(examples, key=rank)
    return example_id, examples[example_id]


def build(corpus, supervision, out):
    """Use a small, exposed dev cohort separated from the train demonstrations."""
    dev, docs, examples = conditioned_examples(corpus, supervision)

    enrollments = (("conditional_binary", 8), ("unconditional_binary", 4))
    public, labels, retrieval = {}, {}, {}
    seen_docs, seen_hashes = set(), set()
    payloads = {arm: {} for arm in ARMS}
    for stratum, count in enrollments:
        selected = 0
        ordered = sorted(dev, key=lambda row: digest(canonical([PROTOCOL, "cohort", row["id"]])))
        for row in ordered:
            url = row["url"]
            document_hash = _digest_doc(docs[url])
            if url in seen_docs or document_hash in seen_hashes or track(row) != stratum:
                continue
            catalog = _units(docs[url]["contents"])
            label = annotations(row)
            if any(c not in catalog.values() for _, cs in label["answers"] for c in cs):
                continue
            ev_case = {"policy": catalog, "scenario": row["scenario"], "question": row["question"]}
            example_id, (example_row, _, (example, annotation)) = choose_example(row, examples)
            inputs = {"evaluation_case": ev_case, "training_example": example}
            cid = "s-" + digest(canonical([PROTOCOL, row["id"], ev_case]))[:24]
            if cid in public:
                raise ValueError("anonymous evaluation ID collision")
            common = {"instruction": PROMPT, "schema": SCHEMA, "inputs": inputs}
            annotated = common | {"inputs": inputs | {"training_example": example | {"annotation": annotation}}}
            if len(_pack_group({cid: annotated}, [cid])) > MAX_WIRE:
                continue
            public[cid] = ev_case
            labels[cid] = {"track": stratum, "published": label, "index_id": row["id"], "url": url,
                           "document_sha256": document_hash}
            retrieval[cid] = {"example_id": example_id, "url": example_row["url"],
                              "document_sha256": _digest_doc(docs[example_row["url"]])}
            payloads[ARMS[0]][cid], payloads[ARMS[1]][cid] = common, annotated
            seen_docs.add(url)
            seen_hashes.add(document_hash)
            selected += 1
            if selected == count:
                break
        if selected != count:
            raise ValueError(f"{stratum}: eligible documents are insufficient")

    for cid in public:
        annotated_inputs = payloads[ARMS[1]][cid]["inputs"]
        baseline = payloads[ARMS[0]][cid]
        example_without = {k: v for k, v in annotated_inputs["training_example"].items() if k != "annotation"}
        if (payloads[ARMS[1]][cid] | {"inputs": annotated_inputs | {"training_example": example_without}}) != baseline:
            raise ValueError("the published annotation must be the sole prompt difference")

    groups = _paired_groups(payloads[ARMS[1]])
    jobs = []
    for arm, requests in payloads.items():
        for n, group in enumerate(groups, 1):
            key = f"supervision-{arm}-{n:02}"
            wire = _pack_group(requests, group)
            if len(wire) > MAX_WIRE:
                raise ValueError("prepared packet exceeds the delivery cap")
            seal_bytes(out / "wires" / f"{key}.txt", wire)
            delivery = prepare_delivery(wire, (out / "deliveries" / key).resolve())
            jobs.append({"key": key, "arm": arm, "bytes": len(wire), "ids": group,
                         "members": {cid: [cid] for cid in group},
                         "wire_sha256": digest(wire), "delivery_sha256": digest(delivery.read_bytes())})
    seal(out / "public.json", public)
    seal(out / "evaluator/labels.json", labels)
    seal(out / "demonstration-sources.json", retrieval)
    manifest = {"protocol": PROTOCOL, "model": MODEL, "enrollment": len(public), "jobs": jobs,
                "arms": list(ARMS), "draws_per_case_per_arm": 1, "retry_limit": 0,
                "primary_track": enrollments[0][0], "primary_measure": PRIMARY,
                "public_sha256": digest(canonical(public)), "labels_sha256": digest(canonical(labels)),
                "supervision_sha256": digest((supervision / "train-conditioned.json").read_bytes()),
                "document_separation": "No shared document URLs or exact document contents between dev and examples.",
                "scope": "Previously exposed real dev documents. This is an in-context supervision comparison.",
                "dispatch_authorized": False}
    seal(out / "registration.json", manifest)
    return manifest


def _decode(raw, source):
    if not isinstance(raw, dict) or set(raw) != {"branches"} or not isinstance(raw["branches"], list):
        return None
    branches = raw["branches"]
    if len(branches) > 12:
        return None
    decoded = []
    for branch in branches:
        if (not isinstance(branch, dict) or set(branch) != {"answer", "condition_ids"}
                or not isinstance(branch["answer"], str) or not branch["answer"].strip()
                or not isinstance(branch["condition_ids"], list)
                or any(not isinstance(k, str) or k not in source for k in branch["condition_ids"])):
            return None
        ids = branch["condition_ids"]
        if len(set(ids)) != len(ids):
            return None
        decoded.append([branch["answer"], [source[key] for key in ids]])
    return decoded


def capture_first_replies(out, registration, *, allow_escaped_review_footer=False):
    """Read terminal first replies pinned to the registered arm and packet."""
    predictions = {arm: {} for arm in registration["arms"]}
    sessions = set()
    for job in registration["jobs"]:
        stage = out / "attempts" / job["key"]
        terminal = read(stage / "terminal.json")
        session = terminal["session_id"]
        if not session or session in sessions:
            raise ValueError("duplicate or missing reader")
        sessions.add(session)
        store = predictions[job["arm"]]
        if terminal["status"] == "delivery_failure":
            store.update({cid: ("delivery_failure", None) for cid in job["ids"]})
            continue
        if terminal["status"] != "verified_reply":
            raise ValueError("each planned packet needs a terminal record")
        reply, wire, usage = ((stage / name).read_bytes() for name in ("reply.bin", "request.bin", "usage.bin"))
        pin = read(stage / "seal.json")
        native = json.loads(usage)
        if (pin != {"reply_sha256": digest(reply), "request_sha256": digest(wire), "usage_sha256": digest(usage)}
                or pin["request_sha256"] != job["wire_sha256"] or native["session_id"] != session
                or native["model"] != MODEL or native["delivery_manifest_sha256"] != job["delivery_sha256"]):
            raise ValueError("recorded first reply differs from its expected receipt")
        parsed = parse_records(job["ids"], reply, allow_escaped_review_footer=(
            allow_escaped_review_footer and native.get("role") == "assessment"
        ))
        for row in parsed["cases"]:
            store[row["id"]] = (row["status"], (row["row"] or {}).get("response"))
    return predictions


def score(out):
    """Score both arms over all positions using sealed first replies only."""
    registration = read(out / "registration.json")
    public, labels = (read(out / n) for n in ("public.json", "evaluator/labels.json"))
    if any(digest(canonical(value)) != registration[key] for value, key in
           ((public, "public_sha256"), (labels, "labels_sha256"))):
        raise ValueError("staged evaluation data differs from its registration")
    predictions = capture_first_replies(out, registration)
    by_case = {}
    summaries = {}
    for arm, cases in predictions.items():
        if cases.keys() != public.keys():
            raise ValueError("terminal cases must conserve enrollment")
        for cid, (status, answer) in cases.items():
            reference = labels[cid]
            decoded = _decode(answer, public[cid]["policy"]) if status == "present" else None
            if status == "present":
                status = "invalid" if decoded is None else "valid" if decoded else "abstain"
            values = score_answers(decoded, reference["published"]["answers"]) if decoded is not None else {
                key: 0.0 for key in METRIC_NAMES}
            outcome = None
            if reference["track"] == "unconditional_binary":
                expected = reference["published"]["answers"][0][0].casefold()
                outcome = status
                if decoded is not None and len(decoded) == 1 and not decoded[0][1]:
                    pair = (decoded[0][0].strip().casefold(), expected)
                    outcome = {("yes", "yes"): "TP", ("no", "no"): "TN",
                               ("yes", "no"): "FP", ("no", "yes"): "FN"}.get(pair, "nonbinary")
                elif decoded:
                    outcome = "qualified_or_multiple"
            by_case.setdefault(cid, {})[arm] = {"status": status, "decoded": decoded, "metrics": values,
                                               "binary_outcome": outcome}

    for group in ("conditional_binary", "unconditional_binary"):
        subset = [arms for cid, arms in by_case.items() if labels[cid]["track"] == group]
        counts = Counter()
        summary = {}
        for arm in ARMS:
            summary[arm] = {"status": Counter(p[arm]["status"] for p in subset),
                "mean": {key: sum(p[arm]["metrics"][key] for p in subset) / len(subset) for key in METRIC_NAMES}}
            if group == "unconditional_binary":
                summary[arm]["published_confusion"] = Counter(p[arm]["binary_outcome"] for p in subset)
        for pair in subset:
            before, after = (pair[arm]["metrics"][PRIMARY] for arm in ARMS)
            counts["gain" if before < after else "loss" if before > after else "same"] += 1
        summaries[group] = {"enrolled": len(subset), "arms": summary, "paired_exact_changes": counts}
    result = {"summary": summaries, "cases": by_case}
    seal(out / "paired-results.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "score"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--supervision", type=Path)
    args = parser.parse_args()
    if args.action == "build":
        if args.corpus is None or args.supervision is None:
            parser.error("--corpus and --supervision are required for build")
        result = build(args.corpus, args.supervision, args.out)
    else:
        result = score(args.out)["summary"]
    print(canonical(result).decode())


if __name__ == "__main__":
    main()
