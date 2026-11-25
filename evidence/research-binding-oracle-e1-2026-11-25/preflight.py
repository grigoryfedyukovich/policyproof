"""Verify frozen E1 inputs and reconcile Fixed-106 against the original local ledger."""

import argparse
import json
import subprocess
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from prepare import CORPUS, FAMILIES, ROOT, RUN, exposure, fold, pin, public_row, read, save, uri

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source

BASE = "ffd767ca3023ed437beb7628c5b31b84343d9508"
ATTACHMENTS = Path("/Users/usi/Downloads")
MANIFEST = "policyproof-latest.json"
PROTOCOL = "policyproof-research-experiment-protocol-2026-11-25.json"
MEMO = "policyproof-research-direction-2026-11-25.pdf"
ACTIONS = {
    "baseline": 60,
    "target": 42,
    "rule": 42,
    "binding": 42,
    "fact": 42,
    "target+rule": 6,
    "binding+fact": 6,
}


def verify_attachments(archive):
    latest = read(ATTACHMENTS / MANIFEST)
    assert read(ATTACHMENTS / PROTOCOL)["baseline"] == latest
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    assert head == BASE == latest["source_commit_from_zip_comment"]
    raw = archive.read_bytes()
    assert len(raw) == latest["size_bytes"] and pin(raw) == latest["sha256"]
    with zipfile.ZipFile(archive) as zipped:
        assert zipped.comment.decode() == BASE
        assert zipped.testzip() is None
    return {name: pin((ATTACHMENTS / name).read_bytes()) for name in (MANIFEST, PROTOCOL, MEMO)} | {
        "baseline_zip": pin(raw)
    }


def verify_cohort():
    cohort = read(RUN / "cohort.json")
    assert cohort["baseline"] == BASE and len(cohort["cases"]) == 60
    assert cohort["family_rules_sha256"] == pin(io._canonical(FAMILIES))
    assert cohort["family_caps"] == dict.fromkeys(FAMILIES, 5)
    assert cohort["provenance_sha256"] == pin((RUN / "operator-provenance.json").read_bytes())
    private = read(RUN / "operator-provenance.json")
    assert set(private) == {row["case"] for row in cohort["cases"]}
    for name, digest in cohort["source_pins"].items():
        assert pin((CORPUS / f"{name}.json").read_bytes()) == digest
    known_ids, known_urls, pins = exposure()
    assert cohort["exposure_pins"] == pins
    original = {row["id"]: public_row(row) for row in read(CORPUS / "test_no_answer.json")}
    history = [public_row(r) for r in read(CORPUS / "dev.json") + read(CORPUS / "train.json")]
    known_urls.update(uri(row["url"]) for row in history)
    question_keys = {(fold(row["question"]), fold(row["scenario"])) for row in history}
    original_urls, review_ids, wire_hashes = set(), set(), set()
    doc_counts = Counter()
    lane_counts = Counter()
    for row in cohort["cases"]:
        case = row["case"]
        assert set(row["references"]) == {"reader-a", "reader-b"}
        assert row["inference_slots"][0] == "baseline" and len(set(row["inference_slots"])) == 4
        assert (
            len(row["inference_slots"]) + len(row["references"])
            == cohort["max_model_responses_per_case"]
            == 6
        )
        lane_counts.update(row["inference_slots"])
        provenance = private[case]
        natural = original[provenance["archive_id"]]
        u = uri(natural["url"])
        assert natural["id"] not in known_ids and u not in known_urls
        assert u == uri(provenance["source_url"]) and u[1].lstrip("/") in FAMILIES[row["family"]]
        assert (fold(natural["question"]), fold(natural["scenario"])) not in question_keys
        question_keys.add((fold(natural["question"]), fold(natural["scenario"])))
        original_urls.add(u)
        doc_counts[u] += 1
        public = None
        for job in row["references"].values():
            raw = (RUN / job["path"]).read_bytes()
            assert pin(raw) == job["sha256"] and len(raw) <= 180_000
            assert raw == io._canonical(qa._strict(raw))
            assert job["sha256"] not in wire_hashes
            wire_hashes.add(job["sha256"])
            packet = qa._strict(raw)
            source.verify_source_review_request(packet)
            assert packet["public"]["id"] not in review_ids
            review_ids.add(packet["public"]["id"])
            this_public = dict(packet["public"], id=case)
            if public is None:
                public = this_public
            assert this_public == public
        assert public is not None
        assert (
            public["question"] == natural["question"] and public["scenario"] == natural["scenario"]
        )
        assert pin(public["policy_text"].encode()) == provenance["source_sha256"]
        baseline = qa.prepare_prediction(public, protocol=qa.PREDICTION_PROTOCOL_V2)
        assert pin(io._canonical(baseline)) == row["baseline_request_sha256"]
    assert len(review_ids) == len(wire_hashes) == 120
    assert len(original_urls) == cohort["distinct_documents"] and max(doc_counts.values()) <= 2
    assert lane_counts == ACTIONS
    return {
        "cohort_sha256": pin((RUN / "cohort.json").read_bytes()),
        "cases": len(cohort["cases"]),
        "policy_programme_families": len(cohort["family_caps"]),
        "unique_policy_documents": len(original_urls),
        "publisher_count": len({url[0] for url in original_urls}),
        "source_only_requests": len(review_ids),
        "inference_slots": dict(lane_counts),
        "max_responses": len(review_ids) + sum(lane_counts.values()),
    }


def reconcile():
    observed = ROOT / "evidence/policy-qa-fixed106-source-audit-2026-11-21/paired-score.json"
    data = read(observed)
    cases = data["cases"]
    source_references = {case: row["classification"] for case, row in cases.items()}
    qualified = {
        case: ref for case, ref in source_references.items() if ref in {"yes", "no", "abstain"}
    }
    hits = defaultdict(set)
    outcomes = defaultdict(Counter)
    for case, ref in qualified.items():
        for arm, answer in cases[case]["arm_answers"].items():
            if ref == answer and ref in {"yes", "no"}:
                hits[arm].add(case)
            outcomes[arm][f"{ref}/{answer}"] += 1
    union = set.union(*hits.values())
    direct = hits["v2_direct"]
    missed = sorted({c for c, ref in qualified.items() if ref in {"yes", "no"}} - union)
    assert (
        len(cases) == 106
        and len(qualified) == 75
        and Counter(qualified.values()) == {"yes": 20, "no": 20, "abstain": 35}
    )
    assert len(outcomes) == 10 and all(sum(group.values()) == 75 for group in outcomes.values())
    assert len(union) == 39 and union == direct and len(missed) == 1
    assert all(source_references[case] != cases[case]["published"] for case in missed)
    return {
        "source_relative_path": str(observed.relative_to(ROOT)),
        "source_sha256": pin(observed.read_bytes()),
        "qualified": dict(Counter(qualified.values())),
        "unqualified": 106 - len(qualified),
        "arm_outcomes": {arm: dict(counts) for arm, counts in outcomes.items()},
        "union_of_exact_case_ids": sorted(union),
        "v2_exact_case_ids": sorted(direct),
        "uncovered_determinate": missed,
        "source_readers_repeated": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ATTACHMENTS / "policyproof-main.zip")
    args = parser.parse_args()
    result = {
        "input_pins": verify_attachments(args.archive),
        "cohort": verify_cohort(),
        "retrospective_reanalysis_sha256": save("fixed106-reconciled.json", reconcile()),
    }
    print(json.dumps(result, sort_keys=True))
    save("offline-preflight.json", result)


if __name__ == "__main__":
    main()
