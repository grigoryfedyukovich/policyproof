"""Prepare a label-blind E1 cohort and freeze its two source-review requests per case."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source
from bench.arcbench.dataset import doc_plain_text

RUN = Path(__file__).resolve().parent
ROOT = RUN.parents[1]
CORPUS = ROOT.parent / "ConditionalQA/v1_0"
SALT = "policyproof-e1-binding-oracle-2026-11-25-v2"
FACTORS = ("target", "rule", "binding", "fact")
INTERACTIONS = ("target+rule", "binding+fact")
# Group distinct source programmes before examining any response or reference.
FAMILIES = {
    "corporate-accounts-and-direct-tax": (
        "annual-accounts",
        "running-a-limited-company",
        "tax-limited-company-gives-to-charity",
        "strike-off-your-company-from-companies-register",
        "tax-company-benefits",
    ),
    "vat-reporting-and-payment": (
        "vat-builders",
        "vat-margin-schemes",
        "pay-vat",
        "vat-returns",
    ),
    "workplace-disputes-and-collective-rights": (
        "if-your-business-faces-industrial-action",
        "solve-workplace-dispute",
        "working-with-trade-unions",
        "overtime-your-rights",
        "handing-in-your-notice",
        "whistleblowing",
        "complain-trade-union",
    ),
    "immigration-entry-and-status": (
        "standard-visitor-visa",
        "visa-to-study-english",
        "innovator-visa",
        "child-study-visa",
        "global-talent",
        "derivative-right-residence",
        "apply-to-come-to-the-uk",
    ),
    "planning-and-land-use-appeals": (
        "appeal-planning-decision",
        "appeal-householder-planning-decision",
        "appeal-listed-building-consent-decision",
        "appeal-right-of-way-decision",
        "appeal-decision-consent-display-advertisement",
    ),
    "residential-tenure-and-housing": (
        "private-renting-tenancy-agreements",
        "council-housing",
        "housing-tribunals",
        "housing-association-homes",
        "park-mobile-homes",
        "evicting-tenants",
    ),
    "road-vehicle-regulation": (
        "vehicle-approval",
        "towing-with-car",
        "personalised-vehicle-registration-numbers",
        "car-trailer-driving-test",
        "roadside-vehicle-checks-for-commercial-drivers",
        "vehicle-tax-direct-debit",
        "penalty-points-endorsements",
    ),
    "criminal-procedure-and-sentencing": (
        "arrested-your-rights",
        "young-people-in-custody",
        "youth-crime-prevention-programmes",
        "guide-to-probation",
        "getting-parole",
        "going-to-court-victim-witness",
        "prison-life",
    ),
    "schools-and-child-welfare": (
        "types-of-school",
        "complain-about-school",
        "becoming-foster-parent",
        "if-your-child-is-taken-into-care",
    ),
    "rural-environment-and-animal-regulation": (
        "protecting-rural-landscapes-and-features",
        "farm-and-livery-horses",
        "freshwater-rod-fishing-rules",
        "horse-passport",
        "fishing-licences",
        "control-dog-public",
    ),
    "old-age-and-pension-entitlements": (
        "deferring-state-pension",
        "personal-pensions-your-rights",
        "state-pension",
        "plan-retirement-income",
        "over-80-pension",
    ),
    "compensation-and-civil-claims": (
        "claim-compensation-criminal-injury",
        "claim-compensation-if-affected-by-hs2",
        "make-court-claim-for-money",
        "compensation-after-accident-or-injury",
    ),
}
AUX = (
    r"am|are|can|could|did|do|does|had|has|have|is|may|might|must|shall|should|was|were|will|would"
)
POLAR = re.compile(rf"^\s*(?:{AUX})\b", re.I)
INDIRECT = re.compile(
    r"^\s*(?:can|could|would|will|do)\s+you\s+(?:tell|explain|advise|know|describe|list|show)\b",
    re.I,
)

CHOICE = re.compile(rf"\bor\s+(?:{AUX})\b|\bor\s+directly\s+to\b", re.I)
INDIRECT_ADVICE = re.compile(r"^\s*is there any advi[cs]e about (?:what|how|when|where)\b", re.I)


def pin(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as file:
            file.write(data)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ValueError(f"frozen bytes differ for {path.name}") from None
    return pin(data)


def save(name, value):
    return write(RUN / name, io._canonical(value))


def fold(text):
    return " ".join(text.casefold().split())


def uri(url):
    value = urlsplit(url)
    return value.netloc.removeprefix("www."), value.path.rstrip("/")


def public_row(row):
    return {key: row[key] for key in ("id", "url", "question", "scenario")}


def exposure():
    previous = RUN.parent / "prospective-policy-qa-binary-2026-11-24/qualified/preflight.json"
    doc = read(previous)
    ids = set(doc["prior_exposed_train_cases"])
    urls = {uri(x) for x in doc["prior_exposed_train_urls"]}
    urls.update(uri(job["source_url"]) for job in doc["jobs"])
    pins = {str(previous.relative_to(ROOT)): pin(previous.read_bytes())}
    manifest = RUN / "indexed-exposure-tokens.txt"
    for file in sorted(
        (RUN.parent / "policy-qa-fresh-source-first-coverage").glob("*.literal.matches")
    ) + [manifest]:
        raw = file.read_bytes()
        pins[str(file.relative_to(ROOT))] = pin(raw)
        text = raw.decode()
        ids.update(re.findall(r"\b(?:train|test)-\d+\b", text))
        urls.update(
            uri(tok) for tok in re.findall(r"https?://(?:www\.)?gov\.uk/[A-Za-z0-9._/-]+", text)
        )
    return ids, urls, pins


def schedule(i):
    omitted = i % len(FACTORS)
    lanes = [name for j, name in enumerate(FACTORS) if j != omitted]
    if i % 5 == 0:
        lanes.remove(FACTORS[(omitted + 1) % len(FACTORS)])
        lanes.append(INTERACTIONS[(i // 5) % len(INTERACTIONS)])
    return ["baseline", *lanes]


def main():
    input_paths = {n: CORPUS / f"{n}.json" for n in ("train", "test_no_answer", "dev", "documents")}
    historical = [public_row(r) for r in read(input_paths["train"]) + read(input_paths["dev"])]
    inputs = [public_row(r) for r in read(input_paths["test_no_answer"])]
    assert all(
        set(r) == {"id", "url", "question", "scenario"} for r in read(input_paths["test_no_answer"])
    )
    docs = {uri(r["url"]): r for r in read(input_paths["documents"])}
    ids, urls, exposure_pins = exposure()
    urls.update(uri(r["url"]) for r in historical)
    previous_questions = {(fold(r["question"]), fold(r["scenario"])) for r in historical}
    old_text = {pin(fold(doc_plain_text(docs[u]["contents"])).encode()) for u in urls if u in docs}
    family_for = {slug: family for family, slugs in FAMILIES.items() for slug in slugs}
    assert len(family_for) == sum(map(len, FAMILIES.values()))
    totals = Counter()
    by_document = Counter()
    exclusions = Counter()
    rows = []
    private = {}
    for original in sorted(inputs, key=lambda r: pin((SALT + "/" + r["id"]).encode())):
        url = uri(original["url"])
        key = (fold(original["question"]), fold(original["scenario"]))
        family = family_for.get(url[1].lstrip("/"))
        if not family or url not in docs:
            exclusions["out_of_declared_family_pool"] += 1
            continue
        if url in urls or original["id"] in ids or key in previous_questions:
            exclusions["historical_document_or_question_overlap"] += 1
            continue
        question = original["question"]
        if (
            question.count("?") != 1
            or not POLAR.match(question)
            or INDIRECT.match(question)
            or CHOICE.search(question)
            or INDIRECT_ADVICE.match(question)
        ):
            exclusions["outside_single_polar_question_shape"] += 1
            continue
        policy = doc_plain_text(docs[url]["contents"])
        if pin(fold(policy).encode()) in old_text:
            exclusions["historical_normalized_policy_overlap"] += 1
            continue
        if totals[family] == 5 or by_document[url] == 2:
            exclusions["frozen_sampling_caps"] += 1
            continue
        case = "c-" + pin((SALT + "/case/" + original["id"]).encode())[:24]
        public = dict(id=case, policy_text=policy, question=question, scenario=original["scenario"])
        # Preflight the common baseline now. Only source-reader packets are issued.
        baseline = qa.prepare_prediction(public, protocol=qa.PREDICTION_PROTOCOL_V2)
        reference = {}
        for arm in ("reader-a", "reader-b"):
            review_id = "c-" + pin(f"{SALT}/{arm}/{case}".encode())[:24]
            reference[arm] = source.prepare_source_review(dict(public, id=review_id))
        if (
            max(map(lambda data: len(io._canonical(data)), (baseline, *reference.values())))
            > 180_000
        ):
            exclusions["packet_size"] += 1
            continue
        requests = {}
        for arm, packet in reference.items():
            source.verify_source_review_request(packet)
            path = f"review-requests/{arm}/{packet['public']['id']}.json"
            requests[arm] = {"path": path, "sha256": save(path, packet)}
        rows.append(
            dict(
                case=case,
                family=family,
                references=requests,
                baseline_request_sha256=pin(io._canonical(baseline)),
            )
        )
        private[case] = dict(
            archive_id=original["id"],
            source_url=original["url"],
            title=docs[url]["title"],
            source_sha256=pin(policy.encode()),
        )
        totals[family] += 1
        by_document[url] += 1
        previous_questions.add(key)
    rows.sort(key=lambda row: (row["family"], pin((SALT + row["case"]).encode())))
    for i, row in enumerate(rows):
        row["inference_slots"] = schedule(i)
    save(
        "cohort.json",
        {
            "schema": "policyproof-e1-preflight-v1",
            "baseline": "ffd767ca3023ed437beb7628c5b31b84343d9508",
            "status": "labeled_source_adjudication_pending",
            "cases": rows,
            "family_caps": dict(totals),
            "distinct_documents": len(by_document),
            "family_definition": "policy programme grouping within one GOV.UK publisher",
            "source_pins": {n: pin(p.read_bytes()) for n, p in input_paths.items()},
            "exposure_pins": exposure_pins,
            "provenance_sha256": save("operator-provenance.json", private),
            "exclusions": dict(exclusions),
            "family_rules_sha256": pin(io._canonical(FAMILIES)),
            "max_model_responses_per_case": 6,
            "max_external_source_operations_per_case": 2,
        },
    )
    print(
        json.dumps(
            {
                "n": len(rows),
                "families": dict(totals),
                "documents": len(by_document),
                "exclusions": dict(exclusions),
                "lanes": dict(Counter(lane for r in rows for lane in r["inference_slots"])),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
