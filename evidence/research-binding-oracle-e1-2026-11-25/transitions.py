"""Export case-level E1 transitions from the closed and scored inference wave."""

import csv
import io
from collections import Counter

from prepare import RUN, pin, read, write
from score import outcome


def main():
    ref_path = RUN / "source-references.json"
    ledger_path = RUN / "inference-ledger.json"
    ref, ledger, scored = map(read, (ref_path, ledger_path, RUN / "score.json"))
    if (
        not ledger["closed"]
        or scored["reference_sha256"] != pin(ref_path.read_bytes())
        or scored["inference_sha256"] != pin(ledger_path.read_bytes())
    ):
        raise ValueError("transition inputs do not match the closed score")
    cohort = read(RUN / "cohort.json")
    launch = read(RUN / "inference-launch.json")
    jobs = {(j["case"], j["arm"]): j.get("job", "") for j in launch["jobs"]}
    packet = read(RUN / "native-source-packet.json")
    counts = Counter()
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter="\t", lineterminator="\n")
    writer.writerow(
        (
            "index",
            "case",
            "programme",
            "arm",
            "reference",
            "baseline",
            "treatment",
            "baseline_outcome",
            "treatment_outcome",
            "available",
            "reason",
            "baseline_job",
            "treatment_job",
            "question",
        )
    )
    for i, row in enumerate(cohort["cases"]):
        case = row["case"]
        reference = ref["reference_by_case"][case]
        results = ledger["by_case"][case]
        base = results["baseline"]["output"]
        for arm in row["inference_slots"]:
            if arm == "baseline":
                continue
            treatment = results[arm]["output"]
            before, after = outcome(reference, base), outcome(reference, treatment)
            counts[arm, f"{before}->{after}"] += 1
            writer.writerow(
                (
                    i,
                    case,
                    row["family"],
                    arm,
                    reference,
                    base,
                    treatment,
                    before,
                    after,
                    treatment != "not_run",
                    results[arm].get("reason", ""),
                    jobs[case, "baseline"],
                    jobs[case, arm],
                    packet["cases"][case]["public"]["question"],
                )
            )
    expected = {
        (arm, transition): number
        for arm, data in scored["paired"].items()
        for transition, number in data["transitions"].items()
    }
    if counts != expected or sum(counts.values()) != 180:
        raise ValueError("transition table does not reproduce all 180 assigned treatment positions")
    write(RUN / "inference-transitions.tsv", buffer.getvalue().encode())
    print("Verified 180 paired transitions against the sealed score")


if __name__ == "__main__":
    main()
