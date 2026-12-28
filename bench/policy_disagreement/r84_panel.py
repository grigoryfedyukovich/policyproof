"""Screen and freeze a prospective Cedar panel under separate reference custody."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import permutations, product
from pathlib import Path
from tempfile import TemporaryDirectory

from app.verifier.cedar import CedarComparisonError, CedarRevision, _Cedar

from bench.policy_authoring_feedback.logic import formula

from . import r83_portfolio as portfolio
from . import r84_core as core
from .fresh_trial import CEDAR
from .mutations import expr_data
from .r8_clauses import sentences
from .r8_synthesis import bits
from .study import digest, file_hash, read, stable, write
from .witness import cedar_domain

OUTPUT = "policyproof-r84-panel-v1"


def permutations_by_profile(domain):
    rows = [tuple(row.values()) for row in domain.rows]
    index = {row: i for i, row in enumerate(rows)}
    return [
        [index[tuple(row[j] for j in order)] for row in rows]
        for order in permutations(range(len(domain.names)))
    ]


def canonical(vector, permutations_):
    return min("".join(vector[i] for i in order) for order in permutations_)


def archived_signatures(root, domain, orders):
    archives, _, _ = portfolio.archive(root, deep=True)
    signatures = set()
    for held, guard, _, _, _ in portfolio.panel_data(archives).values():
        for key, family in held.items():
            truth = family["rows"] | guard[key]
            signatures.add(canonical(bits(truth[str(i)] for i in range(64)), orders))
    return signatures


def validate_native(item):
    source, vector, expression, cedar = item
    with TemporaryDirectory(prefix="policyproof-r84-qualification-") as work:
        revision = CedarRevision(cedar.encode(), expression)
        runner = _Cedar(CEDAR, Path(work), revision, revision)
        runner.validate("before")
        observed = bits(runner.decide("before", row) for row in product((False, True), repeat=6))
    if observed != vector:
        raise CedarComparisonError("Cedar disagrees with the submitted reviewed formula")
    return source, digest(cedar.encode())


def screen(input_path, archived, output, workers):
    domain = cedar_domain()
    orders = permutations_by_profile(domain)
    old_signatures = archived_signatures(archived, domain, orders)
    raw = read(input_path)
    candidates, rejected, work = {}, {}, []
    for key, row in sorted(
        raw.items(), key=lambda entry: digest(f"{core.CONFIG.seed}/{entry[0]}".encode())
    ):
        try:
            if set(row) != {"source", "family_structure", "cedar", "reviewed"} or any(
                not isinstance(value, str) or not value.strip() for value in row.values()
            ):
                raise ValueError("incomplete source and reference fields")
            source = row["source"]
            anchors = sentences(source)
            if not 3 <= sum(not anchor.structural_note for anchor in anchors.values()) <= 9:
                raise ValueError("source falls outside the registered normative-sentence budget")
            expression = formula(row["reviewed"], domain.fields)
            vector = bits(domain.table(expression))
            if len(set(vector)) != 2:
                raise ValueError("constant policy")
            sample_panel(source, vector, domain)
            signature = canonical(vector, orders)
            if signature in old_signatures:
                raise ValueError("archive-equivalent after Boolean field alignment")
            candidates[key] = row | {
                "vector": vector,
                "expression": expr_data(expression),
                "alignment_signature": signature,
            }
            work.append((key, vector, expression, row["cedar"]))
        except (KeyError, ValueError, RecursionError) as error:
            rejected[key] = str(error)

    def qualify(item):
        try:
            return validate_native(item)
        except CedarComparisonError as error:
            return item[0], error

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for key, native in pool.map(qualify, work):
            if isinstance(native, Exception):
                rejected[key] = str(native)
                del candidates[key]
            else:
                candidates[key]["cedar_sha256"] = native
    write(
        output,
        {
            "candidate_inputs_sha256": file_hash(input_path),
            "cedar_binary_sha256": file_hash(CEDAR),
            "archive_lock_sha256": file_hash(archived / "candidate-lock.json"),
            "order": list(candidates),
            "candidates": candidates,
            "excluded": rejected,
        },
    )
    print("qualified originals", len(candidates), "excluded", len(rejected), flush=True)
    if len(candidates) < core.CONFIG.families:
        raise ValueError(
            f"only {len(candidates)} genuine independently executable sources passed screening"
        )


def order(seed, context, items):
    return sorted(items, key=lambda item: digest(stable([seed, context, item])))


def render(facts, ordinal):
    name = ("Robin", "Samira", "Lee", "Casey", "Adrian", "Kai")[ordinal]
    state = (
        (
            f"{name}'s account is suspended."
            if facts.get("suspended")
            else f"{name}'s account is active and not suspended."
        )
        if "suspended" in facts
        else f"The record gives no account status for {name}."
    )
    group = (
        f"{name} is {'a member' if facts['member'] else 'not a member'}."
        if "member" in facts
        else f"{name}'s membership is unspecified."
    )
    owner = (
        f"{name} {'owns' if facts['owner'] else 'does not own'} the document."
        if "owner" in facts
        else "The record leaves the document owner unspecified."
    )
    category = (
        ("The document is restricted." if facts["restricted"] else "The document is unrestricted.")
        if "restricted" in facts
        else "The document category is unspecified."
    )
    approval = (
        (
            "The request has temporary approval."
            if facts["approved"]
            else "The request has no temporary approval."
        )
        if "approved" in facts
        else "The record leaves temporary approval unspecified."
    )
    action = (
        f"{name} requests {'editing' if facts['edit'] else 'reading'}."
        if "edit" in facts
        else f"{name} requests access without specifying reading or editing."
    )
    return " ".join((action, group, owner, category, state, approval))


def sample_panel(source, vector, domain):
    seed = core.source_seed(source)
    selected = []
    used = set()
    partials = []
    for field in domain.names:
        mask = 1 << (len(domain.names) - 1 - domain.names.index(field))
        partials.extend((field, i, i | mask) for i in range(64) if i & mask == 0)
    for is_open in (False, True):
        candidates = [
            item
            for item in partials
            if (vector[item[1]] != vector[item[2]]) == is_open and not used.intersection(item[1:])
        ]
        field, first, second = order(seed, f"partial-{is_open}", candidates)[0]
        facts = {key: val for key, val in domain.rows[first].items() if key != field}
        selected.append((facts, [first, second]))
        used.update((first, second))
    complete = []
    for value in ("0", "1"):
        choices = [i for i in range(64) if vector[i] == value and i not in used]
        complete.extend(order(seed, f"complete-{value}", choices)[:2])
    if len(complete) != 4:
        raise ValueError("insufficient distinct complete narratives")
    for i in order(seed, "complete-positions", complete):
        selected.insert(0, (domain.rows[i], [i]))
    used.update(complete)
    development = sorted(
        order(seed, "development", set(range(64)) - used)[: core.CONFIG.development_profiles]
    )
    reserved = sorted(set(range(64)) - set(development))
    cases = {}
    for ordinal, (facts, completions) in enumerate(selected):
        cases[f"request-{ordinal + 1:02d}"] = {
            "scenario": render(facts, ordinal),
            "facts": facts,
            "completions": completions,
        }
    return development, reserved, cases


def freeze(screened, review_path, root):
    panel, review = read(screened), read(review_path)
    if set(panel["candidates"]) - review.keys() or any(
        item.get("decision") not in ("accept", "reject") or not item.get("reason")
        for item in review.values()
    ):
        raise ValueError("independent prose/reference review inventory is incomplete")
    if panel["cedar_binary_sha256"] != file_hash(CEDAR):
        raise ValueError("native Cedar binary changed after qualification")
    domain = cedar_domain()
    public, cases, references = {}, {}, {}
    seen, structures = set(), set()
    rejected = dict(panel["excluded"])
    for key in panel["order"]:
        row = panel["candidates"][key]
        if review[key]["decision"] == "reject":
            rejected[key] = review[key]["reason"]
            continue
        signature = row["alignment_signature"]
        structure = row["family_structure"].casefold()
        if signature in seen or structure in structures:
            rejected[key] = "behavior or structural family duplicates an already enrolled policy"
            continue
        if len(public) == core.CONFIG.families:
            rejected[key] = "qualified reserve beyond the predeclared panel size"
            continue
        seed = core.source_seed(row["source"])
        slug = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")
        if not slug or slug in public:
            raise ValueError("enrollment has a duplicate or missing family slug")
        guard, reserved, family_cases = sample_panel(row["source"], row["vector"], domain)
        seen.add(signature)
        structures.add(structure)
        public[slug] = {"source": row["source"], "seed": seed, "permitted": guard}
        cases[slug] = {case: item["scenario"] for case, item in family_cases.items()}
        references[slug] = {
            "vector": row["vector"],
            "reviewed": row["expression"],
            "cedar": row["cedar"],
            "reserved": reserved,
            "requests": {
                name: {field: item[field] for field in ("facts", "completions")}
                for name, item in family_cases.items()
            },
            "partial_completion_overlap_with_questions": len(
                set(guard)
                & {
                    i
                    for item in family_cases.values()
                    if len(item["completions"]) > 1
                    for i in item["completions"]
                }
            ),
            "structure": row["family_structure"],
        }
    if len(public) != core.CONFIG.families:
        raise ValueError("independent review did not qualify the full 32-family panel")
    if (
        Counter(len(value["reserved"]) for value in references.values()) != {48: 32}
        or sum(map(len, cases.values())) != 192
    ):
        raise ValueError("prospective profile or narrative total differs from registration")
    root.mkdir(mode=0o700)
    (root / "custody").mkdir(mode=0o700)
    write(root / "sources.json", public)
    write(root / "requests.json", cases)
    write(root / "custody/reference.json", references)
    write(root / "custody/exclusions.json", rejected)
    write(
        root / "freeze.json",
        {
            "protocol": OUTPUT,
            "config": core.CONFIG.record(),
            "native_cedar_sha256": file_hash(CEDAR),
            "materials": {
                name: file_hash(root / name)
                for name in (
                    "sources.json",
                    "requests.json",
                    "custody/reference.json",
                    "custody/exclusions.json",
                )
            },
            "independent_prose_review_sha256": file_hash(review_path),
            "screening_sha256": file_hash(screened),
            "domain_names": list(domain.names),
            "domain_sha256": digest(stable(domain.rows)),
        },
    )


def read_panel(root, *, narratives=False, labels=False):
    record = read(root / "freeze.json")
    domain = cedar_domain()
    if (
        record["protocol"] != OUTPUT
        or record["config"] != core.CONFIG.record()
        or record["domain_sha256"] != digest(stable(domain.rows))
        or record["domain_names"] != list(domain.names)
    ):
        raise ValueError("frozen panel or field ordering changed")
    files = ["sources.json"]
    if narratives:
        files.append("requests.json")
    if labels:
        files += ["custody/reference.json", "custody/exclusions.json"]
        if record["native_cedar_sha256"] != file_hash(CEDAR):
            raise ValueError("native Cedar reference binary changed")
    if any(record["materials"][name] != file_hash(root / name) for name in files):
        raise ValueError("frozen inference or evaluation inputs changed")
    return tuple(read(root / name) for name in files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("screen", "freeze"))
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--review", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.action == "screen":
        if args.archive is None:
            parser.error("screen requires --archive")
        screen(args.input, args.archive, args.output, args.workers)
    else:
        if args.review is None:
            parser.error("freeze requires --review")
        freeze(args.input, args.review, args.output)


if __name__ == "__main__":
    main()
