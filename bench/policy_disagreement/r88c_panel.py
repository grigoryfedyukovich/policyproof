"""Qualify a new Cedar panel against the complete earlier screened pools."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from . import r84_panel as panel
from .r83fg_native import fingerprint
from .study import file_hash, read, write
from .witness import cedar_domain

SEED = "policyproof-r88c-scope-panel-v1"


def normalized(text):
    return " ".join(text.casefold().split())


def screen(candidates, development, prior_panels, output, workers=4):
    alignment = panel.permutations_by_profile(cedar_domain())
    novel = set()
    parents = []
    for prior_path in prior_panels:
        panel.read_panel(prior_path, narratives=True, labels=True)
        record = prior_path / "freeze.json"
        pool = prior_path / "custody/screening.json"
        if file_hash(pool) != read(record)["screening_sha256"]:
            raise ValueError("a prior screened pool differs from its frozen identity")
        parents.extend((record, pool))
        for row in read(pool)["candidates"].values():
            novel.add(("vector", panel.canonical(row["vector"], alignment)))
            novel.add(("source", normalized(row["source"])))
            novel.add(("structure", normalized(row["family_structure"])))
    if len(prior_panels) != 2 or len(set(parents)) != 4:
        raise ValueError("screening requires the distinct R8.4 and R8.6 pools")
    with TemporaryDirectory(prefix="policyproof-r88c-screen-") as work:
        intermediate = Path(work) / "native.json"
        panel.screen(candidates, development, intermediate, workers)
        result = read(intermediate)
    for key, row in list(result["candidates"].items()):
        matches = {
            ("vector", row["alignment_signature"]),
            ("source", normalized(row["source"])),
            ("structure", normalized(row["family_structure"])),
        } & novel
        if matches:
            result["excluded"][key] = "prior screened match by " + ", ".join(
                sorted(label for label, _ in matches)
            )
            del result["candidates"][key]
    result["order"] = panel.order(SEED, "scope policies", result["candidates"])
    result["r88c_eligibility"] = {"seed": SEED, "prior_pools": fingerprint(parents)}
    write(output, result)


def check_screening(screened):
    eligibility = screened.get("r88c_eligibility", {})
    parents = eligibility.get("prior_pools", {})
    if eligibility.get("seed") != SEED or len(parents) != 4 or parents != fingerprint(parents):
        raise ValueError("R8.8c requires intact novelty screening against both prior pools")


def freeze(screened, review, root):
    result = read(screened)
    check_screening(result)
    if read(review).keys() != result["candidates"].keys():
        raise ValueError("review must cover exactly the novel screening survivors")
    panel.freeze(screened, review, root)
    (root / "custody/screening.json").write_bytes(screened.read_bytes())
    (root / "custody/review.json").write_bytes(review.read_bytes())


def verify_custody(root):
    record = read(root / "freeze.json")
    screen_path = root / "custody/screening.json"
    if (
        file_hash(screen_path) != record["screening_sha256"]
        or file_hash(root / "custody/review.json") != record["independent_prose_review_sha256"]
    ):
        raise ValueError("R8.8c panel custody differs from the freeze")
    check_screening(read(screen_path))
