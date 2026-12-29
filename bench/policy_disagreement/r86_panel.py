"""Qualify the R8.6 panel against both earlier Cedar cohorts."""

from __future__ import annotations

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from . import r84_panel as prior
from .study import file_hash, read, write
from .witness import cedar_domain

SEED = "policyproof-r86-independent-panel-v1"


def screen(candidates, development, prior_panel, output, workers, *, initial=None):
    sources, _, references, _ = prior.read_panel(prior_panel, narratives=True, labels=True)
    domain = cedar_domain()
    aligned = prior.permutations_by_profile(domain)
    older_vectors = {prior.canonical(row["vector"], aligned) for row in references.values()}
    older_sources = {" ".join(row["source"].casefold().split()) for row in sources.values()}
    older_structures = {
        " ".join(row["structure"].casefold().split()) for row in references.values()
    }
    previous_pool = prior_panel / "custody/screening.json"
    previous_pool_hash = None
    if previous_pool.is_file():
        previous_pool_hash = file_hash(previous_pool)
        if previous_pool_hash != read(prior_panel / "freeze.json")["screening_sha256"]:
            raise ValueError("the preceding screened candidate pool changed")
        for row in read(previous_pool)["candidates"].values():
            older_vectors.add(prior.canonical(row["vector"], aligned))
            older_sources.add(" ".join(row["source"].casefold().split()))
            older_structures.add(" ".join(row["family_structure"].casefold().split()))
    with TemporaryDirectory(prefix="policyproof-r86-screen-") as work:
        screened = Path(work) / "screened.json"
        prior.screen(candidates, development, screened, workers)
        result = read(screened)
    for key, row in list(result["candidates"].items()):
        if (
            row["alignment_signature"] in older_vectors
            or " ".join(row["source"].casefold().split()) in older_sources
            or " ".join(row["family_structure"].casefold().split()) in older_structures
        ):
            del result["candidates"][key]
            result["excluded"][key] = (
                "matches a previous transfer behavior, source or structural identifier"
            )
    result["order"] = prior.order(SEED, "screened policies", result["candidates"])
    initial_hash = None
    if initial is not None:
        first = read(initial)
        if first.get("r86_eligibility", {}).get("enrollment_seed") != SEED or any(
            result["candidates"].get(key) != row for key, row in first["candidates"].items()
        ):
            raise ValueError("supplemental screening changed an existing qualified proposal")
        result["order"] = list(first["order"]) + [
            key for key in result["order"] if key not in first["candidates"]
        ]
        initial_hash = file_hash(initial)
    result["r86_eligibility"] = {
        "prior_panel_sha256": file_hash(prior_panel / "freeze.json"),
        "prior_screened_pool_sha256": previous_pool_hash,
        "enrollment_seed": SEED,
        "initial_screen_sha256": initial_hash,
    }
    write(output, result)
    print("R8.6 candidates for independent review", len(result["order"]), flush=True)


def freeze(screened, reviews, root):
    result = read(screened)
    if result.get("r86_eligibility", {}).get("enrollment_seed") != SEED:
        raise ValueError("R8.6 needs novelty screening against the previous cohort")
    prior.freeze(screened, reviews, root)
    (root / "custody/screening.json").write_bytes(screened.read_bytes())
    (root / "custody/review.json").write_bytes(reviews.read_bytes())


def verify_custody(root):
    freeze_record = read(root / "freeze.json")
    screened = root / "custody/screening.json"
    reviews = root / "custody/review.json"
    if (
        file_hash(screened) != freeze_record["screening_sha256"]
        or file_hash(reviews) != freeze_record["independent_prose_review_sha256"]
        or read(screened).get("r86_eligibility", {}).get("enrollment_seed") != SEED
    ):
        raise ValueError("independent panel screening or review differs from the freeze")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    steps = parser.add_subparsers(dest="step", required=True)
    qualify = steps.add_parser("screen")
    qualify.add_argument("candidates", type=Path)
    qualify.add_argument("development", type=Path)
    qualify.add_argument("prior_panel", type=Path)
    qualify.add_argument("output", type=Path)
    qualify.add_argument("--workers", type=int, default=4)
    qualify.add_argument("--initial-screen", type=Path)
    enroll = steps.add_parser("freeze")
    enroll.add_argument("screened", type=Path)
    enroll.add_argument("reviews", type=Path)
    enroll.add_argument("root", type=Path)
    args = parser.parse_args()
    if args.step == "screen":
        screen(
            args.candidates,
            args.development,
            args.prior_panel,
            args.output,
            args.workers,
            initial=args.initial_screen,
        )
    else:
        freeze(args.screened, args.reviews, args.root)


if __name__ == "__main__":
    main()
