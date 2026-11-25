"""Qualify literal oracle annotations and seal the registered E1 native inputs."""

import csv
from collections import Counter, defaultdict
from pathlib import Path

from prepare import RUN, pin, read, save, write

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as native

PREFIX = b"Use only the supplied original question, scenario and archived policy. Do not use tools. Return one schema-root JSON object.\n"
CARD_PREFIX = b"Quoted annotations highlight parts of that same evidence. Read them with their original context. A link identifies passages to compare and does not assert that a condition holds.\n"
ROLES = {"actor", "object", "time", "procedure", "quantity", "location"}
FAMILIES = ("target", "rule", "binding", "fact")


def span(public, field, quote):
    text = public[field]
    if not quote.strip() or text.count(quote) != 1:
        raise ValueError(f"non-unique exact {field} span: {quote!r}")
    start = text.index(quote)
    return dict(source=field, start=start, end=start + len(quote), quote=quote)


def anchors(request, source_row):
    catalog = {
        r["citation_id"]: r for r in request["citation_catalog"] if r["source"] == "policy_text"
    }
    reviews = source_row["reviews"].values()
    shared = set.intersection(
        *[
            {r["citation_id"] for r in review.get("cited", []) if r["source"] == "policy_text"}
            for review in reviews
        ]
    )
    return {key: catalog[key] for key in shared}


def make_cards(edit, request, source_row):
    public = request["public"]
    if source_row["public"] != {k: v for k, v in public.items() if k != "id"}:
        raise ValueError("source qualifications do not bind the original public case")
    available = anchors(request, source_row)
    cards = {}
    if edit["focus"] != "-":
        cards["target"] = {"question_focus": span(public, "question", edit["focus"])}
    if edit["observation"] != "-":
        cards["fact"] = {"reported_text": span(public, "scenario", edit["observation"])}
    if edit["rules"] != "-":
        ids = ["c" + value for value in edit["rules"].split(",")]
        text = public["policy_text"]
        passages = {}
        for key in ids:
            record = available[key]
            start, end = record["start"], record["end"]
            if text[start:end] != record["quote"]:
                raise ValueError("operative citation differs from archived text")
            # Complete the original source line when a catalog span is a partial window.
            start = text.rfind("\n", 0, start) + 1
            boundary = text.find("\n", end)
            end = len(text) if boundary == -1 else boundary
            passages[start, end] = dict(
                source="policy_text", start=start, end=end, quote=text[start:end]
            )
        merged = []
        for start, end in sorted(passages):
            if merged and start <= merged[-1]["end"]:
                merged[-1]["end"] = max(end, merged[-1]["end"])
                merged[-1]["quote"] = text[merged[-1]["start"] : merged[-1]["end"]]
            else:
                merged.append(passages[start, end])
        cards["rule"] = {"policy_passages": merged}
    if edit["link"] != "-":
        role, number = edit["link"].split(":")
        key = "c" + number
        anchor = edit["anchor"]
        fields = [field for field in ("question", "scenario") if public[field].count(anchor) == 1]
        if role not in ROLES or key not in available or not fields:
            raise ValueError(
                "binding must link an original span to a jointly cited policy citation"
            )
        cards["binding"] = {
            "comparison_dimension": role,
            "case_anchor": span(public, fields[0], anchor),
            "policy_citation_id": key,
        }
    return cards


def build():
    cohort_path = RUN / "cohort.json"
    source_path = RUN / "native-source-packet.json"
    ref_path = RUN / "source-references.json"
    edits_path = RUN / "card-edits.tsv"
    cohort, packet, references = map(read, (cohort_path, source_path, ref_path))
    cohort_sha = pin(cohort_path.read_bytes())
    if (
        packet["cohort_sha256"] != cohort_sha
        or not references["closed"]
        or references["cohort_sha256"] != cohort_sha
        or references["source_packet_sha256"] != pin(source_path.read_bytes())
    ):
        raise ValueError("source input provenance changed")
    with edits_path.open(newline="") as stream:
        edits = list(csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE))
    if [int(row["index"]) for row in edits] != list(range(len(cohort["cases"]))):
        raise ValueError("one annotation row is required for every enrolled case")
    launch = read(RUN / "native-review-launch.json")
    jobs, all_cards = [], {}
    audit = defaultdict(Counter)
    for item, edit in zip(cohort["cases"], edits, strict=True):
        case = item["case"]
        source_row = packet["cases"][case]
        request = qa.prepare_prediction(
            {**source_row["public"], "id": case}, protocol=qa.PREDICTION_PROTOCOL_V2
        )
        request_bytes = io._canonical(request)
        if pin(request_bytes) != item["baseline_request_sha256"]:
            raise ValueError("baseline request differs from its original seal")
        qa.verify_prediction_request(request)
        try:
            cards = make_cards(edit, request, source_row)
        except (KeyError, ValueError) as err:
            raise ValueError(
                f"card qualification failed at roster index {edit['index']}: {err}"
            ) from err
        all_cards[case] = cards
        io.check_model_request({"public": request["public"], "annotations": cards})
        for arm in item["inference_slots"]:
            factors = [] if arm == "baseline" else arm.split("+")
            missing = [factor for factor in factors if factor not in cards]
            tag = references["reference_by_case"][case]
            audit[arm][tag] += 1
            job = dict(case=case, arm=arm, missing_cards=missing)
            if missing:
                audit[arm]["unavailable"] += 1
            else:
                slot = "j-" + pin(f"e1-inference/{case}/{arm}".encode())[:24]
                selected = {f: cards[f] for f in factors}
                body = (
                    PREFIX
                    + (CARD_PREFIX + io._canonical(selected) + b"\n\n" if selected else b"")
                    + request_bytes
                )
                if len(body) > 200_000:
                    job["unavailable_reason"] = "payload_size"
                    audit[arm]["unavailable"] += 1
                else:
                    job.update(
                        job=slot,
                        request_sha256=write(
                            RUN / "native-inference" / slot / "request.json", request_bytes
                        ),
                        stdin_sha256=write(RUN / "native-inference" / slot / "stdin.txt", body),
                    )
                    audit[arm]["dispatchable"] += 1
            jobs.append(job)
    if len(jobs) != 240 or len({r["job"] for r in jobs if "job" in r}) != sum(
        "job" in r for r in jobs
    ):
        raise ValueError("registered inference slot accounting failed")
    save("oracle-cards.json", {"cohort_sha256": cohort_sha, "case_cards": all_cards})
    availability = dict(audit)
    save(
        "inference-readiness.json",
        {
            "cohort_sha256": cohort_sha,
            "by_arm": availability,
            "card_availability": dict(
                Counter(kind for cards in all_cards.values() for kind in cards)
            ),
            "oracle_qualification_model_calls": 0,
            "external_source_operations": 0,
        },
    )
    state = {
        "cohort_sha256": cohort_sha,
        "pre_dispatch_reference_sha256": pin(ref_path.read_bytes()),
        "oracle_cards_sha256": pin((RUN / "oracle-cards.json").read_bytes()),
        "edits_sha256": pin(edits_path.read_bytes()),
        "argv": launch["argv"],
        "cwd": launch["cwd"],
        "timeout_seconds": launch["timeout_seconds"],
        "jobs": jobs,
        "collector_sha256": pin(Path(__file__).read_bytes()),
        "native_runner_sha256": pin(Path(native.__file__).read_bytes()),
    }
    save("inference-launch.json", state)
    native_jobs = [
        native.PredictionJob(
            RUN / "native-inference" / job["job"], job["request_sha256"], job["stdin_sha256"]
        )
        for job in jobs
        if "job" in job
    ]
    checked = native.resume_first_attempt_batch(
        native_jobs,
        argv=state["argv"],
        cwd=Path(state["cwd"]),
        timeout_seconds=state["timeout_seconds"],
        dispatch=False,
    )
    print("native status", dict(Counter(r["status"] for r in checked["slots"].values())))
    print("availability", availability)


if __name__ == "__main__":
    build()
