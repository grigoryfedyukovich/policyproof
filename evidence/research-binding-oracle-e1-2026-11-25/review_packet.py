"""Assemble a source-only operator packet from the sealed E1 first attempts."""

from collections import Counter
from pathlib import Path

from collect import RUN, native, pin, save
from prepare import read

from bench import answer_specific_source_audit as source


def main():
    launch_path = RUN / "native-review-launch.json"
    closed_path = RUN / "native-review-closed.json"
    launch, closed = read(launch_path), read(closed_path)
    if closed["launch_sha256"] != pin(launch_path.read_bytes()):
        raise ValueError("closed wave differs from the original launch")
    jobs = [
        native.PredictionJob(
            RUN / "native-review" / item["job"], item["request_sha256"], item["stdin_sha256"]
        )
        for item in launch["jobs"]
    ]
    replay = native.resume_first_attempt_batch(
        jobs,
        argv=launch["argv"],
        cwd=Path(launch["cwd"]),
        timeout_seconds=launch["timeout_seconds"],
        dispatch=False,
        stage=launch["stage"],
    )
    if not replay["complete"] or replay["slots"] != closed["slots"]:
        raise ValueError("closed terminals do not reproduce")
    rows = {}
    for entry, job in zip(launch["jobs"], jobs, strict=True):
        path = job.original
        request = read(path / "request.json")
        public = {k: v for k, v in request["public"].items() if k != "id"}
        row = rows.setdefault(entry["case"], {"public": public, "reviews": {}})
        if public != row["public"] or entry["reader"] in row["reviews"]:
            raise ValueError("reader inputs do not match the frozen case")
        terminal = read(path / "terminal.json")
        disposition = {
            **closed["slots"][entry["job"]],
            "job": entry["job"],
            "request_sha256": entry["request_sha256"],
        }
        if disposition["status"] == "completed":
            raw = (path / "response.json").read_bytes()
            capture = source.SourceReviewCapture(
                (path / "request.json").read_bytes(), raw, terminal["receipt"]
            )
            review = source._check_review(
                capture, source.PublicCase.model_validate(request["public"]), {}
            )
            reply = source.SourceReviewReply.model_validate_json(raw)
            cited = [
                item
                for item in request["citation_catalog"]
                if item["citation_id"] in reply.evidence_ids
            ]
            disposition.update(
                reply=reply.model_dump(mode="json"), receipt=review["receipt"], cited=cited
            )
        row["reviews"][entry["reader"]] = disposition
    categories = Counter()
    for row in rows.values():
        if set(row["reviews"]) != {"reader-a", "reader-b"}:
            raise ValueError("each case must retain two reader positions")
        readers = list(row["reviews"].values())
        answers = [d["reply"]["answer"] for d in readers if "reply" in d]
        if len(answers) != 2:
            category = "incomplete"
        elif answers[0] != answers[1]:
            category = "disagreement"
        else:
            category = "agreement_" + answers[0]
        row["pair_status"] = category
        categories[category] += 1
    save(
        "native-source-packet.json",
        {
            "closed_sha256": pin(closed_path.read_bytes()),
            "cohort_sha256": launch["cohort_sha256"],
            "pair_status_counts": dict(categories),
            "cases": rows,
        },
    )
    print(dict(categories))


if __name__ == "__main__":
    main()
