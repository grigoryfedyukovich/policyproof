"""Seal a source-only E2 review slate from original FEC requests and a dated CFR edition."""

import json
from datetime import date, datetime
from pathlib import Path
from xml.etree import ElementTree

from admission import Scope, Supplement, prepare

from bench import answer_specific_experiment_io as io
from bench import answer_specific_source_audit as source
from bench.answer_specific_record_answer import DatedSourceText

ROOT = Path(__file__).resolve().parent
INTAKE = ROOT / "intake"
EDITION_DATE = date(2021, 1, 1)
EDITION_SHA = "74657b2cd04eeef91aa90714ac0089be090f9f7cff247d6b41f3b76407d88a46"
# Page indexes and half-open extracted line ranges. No later ruling is enrolled.
PROJECTS = {
    "2021-02": {
        "question": (0, 8, 11),
        "remove": "Question #1: ",
        "facts": ((0, 5, 8), (0, 18, 31)),
        "initial": ("104.1",),
        "add": ("104.15", "109.20"),
        "subject": "Full Employment Now-Political Action Committee communications",
    },
    "2021-03": {
        "question": (0, 63, 66),
        "remove": "",
        "question_delimiter": "?3",
        "facts": ((0, 73, 75), (1, 45, 58), (1, 62, 67), (1, 77, 81)),
        "initial": ("113.2",),
        "add": ("113.1",),
        "subject": "January 2021 party committees' proposed campaign-funded security",
    },
}


def read(path):
    return json.loads(path.read_bytes())


def write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        if path.read_bytes() != raw:
            raise ValueError(f"frozen output differs: {path.name}")
    else:
        with path.open("xb") as stream:
            stream.write(raw)
    return io._digest(raw)


def sections():
    raw = (INTAKE / "CFR-2021-title11-vol1.xml").read_bytes()
    if io._digest(raw) != EDITION_SHA:
        raise ValueError("annual CFR edition bytes changed")
    root = ElementTree.fromstring(raw)
    if (
        root.findtext("FMTR/TITLEPG/DATE") != "As of January 1, 2021"
        or root.findtext("FMTR/TITLEPG/TITLENUM") != "Title 11"
    ):
        raise ValueError("unexpected CFR title or edition")
    result = {}
    for sec in root.iter("SECTION"):
        number = (sec.findtext("SECTNO") or "").split()
        if number:
            result[number[-1]] = "\n".join(
                paragraph
                for child in sec
                if (paragraph := " ".join("".join(child.itertext()).split()))
            )
    return result


def excerpt(pages, offsets):
    page, start, end = offsets
    return " ".join(" ".join(pages[page].splitlines()[start:end]).split())


def build():
    captures = read(INTAKE / "original-captures.json")
    originals = read(INTAKE / "original-text.json")
    frame_path = INTAKE / "screening-frame.json"
    if set(captures) != set(read(frame_path)["dockets"]) or set(originals) != set(captures):
        raise ValueError("source frame and capture denominators differ")
    regs = sections()
    rows = {}
    for key, capture in captures.items():
        if (
            capture["sha256"] != originals[key]["pdf_sha256"]
            or io._digest((INTAKE / (key + ".pdf")).read_bytes()) != capture["sha256"]
        ):
            raise ValueError("original PDF pin mismatch")
        if key not in PROJECTS:
            reason = {
                "2021-01": "Opinion sought by reference to a multi-part proposed use; no standalone whole-scope polar question was selected.",
                "2021-04": "Joint coordination and in-kind inquiry with alternative future uses; splitting would change the original target.",
            }[key]
            rows[key] = {"disposition": "screened_out", "reason": reason}
            continue
        spec = PROJECTS[key]
        pages = originals[key]["pages"]
        target = excerpt(pages, spec["question"]).removeprefix(spec["remove"])
        if "question_delimiter" in spec:
            head, sep, _ = target.partition(spec["question_delimiter"])
            if not sep:
                raise ValueError("numbered footnote is missing from the original question")
            target = head + "?"
        if target.count("?") != 1 or not target.endswith("?"):
            raise ValueError("original polar target did not reproduce")
        name = "c-" + io._digest(("e2-fec-2021-intake/" + key).encode())[:24]
        public = dict(
            id=name,
            question=target,
            scenario="\n\n".join(excerpt(pages, v) for v in spec["facts"]),
            policy_text="\n\n".join(regs[section] for section in spec["initial"]),
        )
        scope = Scope(
            spec["subject"],
            "US federal campaign finance",
            datetime.strptime(capture["received"], "%m/%d/%Y").date(),
        )
        supplements = []
        for number in spec["add"]:
            text = regs[number]
            raw = text.encode()
            document = DatedSourceText(
                f"CFR-2021-title11-vol1-section-{number}",
                EDITION_DATE,
                raw,
                io._digest(raw),
                ((0, len(text)),),
            )
            write(INTAKE / "sections" / (number + ".txt"), raw)
            supplements.append(Supplement(document, scope, "operative_rule", EDITION_DATE))
        wire, envelope_sha = prepare(public, scope, supplements)
        final = json.loads(wire)["public"]
        if (
            not final["policy_text"].startswith(public["policy_text"] + "\n\n")
            or final["question"] != public["question"]
            or final["scenario"] != public["scenario"]
        ):
            raise ValueError("rule admission changed the question or case facts")
        output = ROOT / "candidate-inputs" / name
        write(output / "original-public.json", io._canonical(public))
        write(output / "shared-final-evidence.json", wire)
        reviews = []
        for arm, contents in (("original", public), ("final", final)):
            for reader in ("a", "b"):
                alias = "c-" + io._digest(f"{name}/{arm}/{reader}".encode())[:24]
                request = source.prepare_source_review({**contents, "id": alias})
                source.verify_source_review_request(request)
                payload = io._canonical(request)
                if len(payload) > 180_000:
                    raise ValueError("source qualification payload exceeds its preflight cap")
                path = ROOT / "source-qualification" / (alias + ".json")
                reviews.append(
                    {
                        "pack": arm,
                        "reader": reader,
                        "path": str(path.relative_to(ROOT)),
                        "sha256": write(path, payload),
                    }
                )
        rows[key] = {
            "case": name,
            "disposition": "packet_ready_review_pending",
            "question_lines": spec["question"],
            "factual_lines": spec["facts"],
            "initial_sections": spec["initial"],
            "added_sections": spec["add"],
            "final_evidence_sha256": envelope_sha,
            "review_slots": reviews,
        }
    report = {
        "intake_sha256": io._digest(frame_path.read_bytes()),
        "original_captures_sha256": io._digest((INTAKE / "original-captures.json").read_bytes()),
        "annual_edition_sha256": EDITION_SHA,
        "docket_denominator": len(captures),
        "cases": rows,
    }
    write(ROOT / "source-qualification-plan.json", io._canonical(report))
    print(
        {
            "screened_dockets": len(rows),
            "cases_prepared": len(PROJECTS),
            "source_review_slots_prepared": sum(
                len(row.get("review_slots", [])) for row in rows.values()
            ),
        }
    )


if __name__ == "__main__":
    build()
