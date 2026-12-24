"""Freeze the SARA 3.1 holdout and issue author packets in the registered order."""

from __future__ import annotations

import argparse
import base64
import io
import json
import re
import tarfile
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from unicodedata import normalize

from app.compiler.z3_compiler import compile_policy
from app.dsl.ast import Claim, FrozenModel, PolicyModule
from pydantic import Field, model_validator
from z3 import Z3Exception

from .sara_reference import RELEASE_SHA256, RELEASE_URL, read, split

PROTOCOL = "policyproof-sara-1"
MAX_CASES = 60
MIN_STUDY_CASES = 30
CASE = re.compile(r"s(?P<section>[0-9]+)(?:_[A-Za-z0-9_]+)?_(?:pos|neg)")
TEXT = re.compile(r"^% Text\s*\n(.*?)\n% Question\s*\n(.*?)\n% Facts", re.M | re.S)
CROSS_REFERENCE = re.compile(r"\bsections?[ \t]+([0-9]+)\b", re.I)
SETTINGS = {
    "model": "gpt-6-luna",
    "reasoning": "medium",
    "attempts_per_slot": 1,
    "case_output_budget_tokens": 8192,
    "policy_output_budget_tokens": 16384,
    "case_timeout_seconds": 240,
    "policy_timeout_seconds": 600,
    "solver_timeout_ms": 2000,
    "external_tools": False,
}
COMMON = (
    "Use only this packet and the supplied SARA statute text. Use no external tools or resources. "
    "Return one raw JSON object with no code fences. Use the SHA-256 of the exact input packet "
    "bytes supplied by the operator and your assigned isolated session identifier. Do not apply "
    "current tax-law rules or unstated facts. The released text defines the scope of this task."
)
DSL = (
    'Use the native PolicyProof typed DSL. A reference is {"op":"ref","symbol_id":"x"}. '
    'A Boolean literal is {"op":"bool","bool_value":true} and an integer uses '
    '{"op":"int","int_value":3}. AND, OR, ADD and MUL use a nonempty args array. '
    'For example, multiply using {"op":"mul","args":[{"op":"ref","symbol_id":"x"},'
    '{"op":"int","int_value":3}]}. Use numeric symbols in arithmetic. An implication '
    "uses antecedent and consequent. NOT uses arg. EQ, NE, LT, LE, GT, GE, SUB and DIV use left "
    "and right. Write operation names in lower case. Use only the fields for the selected "
    "operation. Absence of a scenario fact leaves it unconstrained."
)
DIRECT_INSTRUCTIONS = COMMON + (
    " Decide whether the scenario and supplied statute entail the question as written. "
    "Use entailment for a supported conclusion, non_entailment when the supplied evidence "
    "does not entail it, and abstain when you cannot determine the benchmark result."
)
POLICY_INSTRUCTIONS = (
    COMMON
    + " "
    + DSL
    + (
        " Translate the primary statute once, using the other sections as reference context. "
        "Use reusable typed symbols and explicit rules. Scope unsupported provisions explicitly. "
        "The model must have the supplied module ID and source document IDs. Each rule must cite "
        "at least one supplied document span by exact decoded character offsets. You have no cases "
        "in this task. Return status translated and the typed module, or abstain with a reason."
    )
)
EXTRACT_INSTRUCTIONS = (
    COMMON
    + " "
    + DSL
    + (
        " Extract case facts and the exact question as one typed claim using only the locked "
        "declarations. Use the assigned claim ID and copy the supplied question into source_text. "
        "Use explicit facts and scenario-supported inferences only. Do not add policy rules, "
        "predict an answer, or assert the conclusion as a fact. Return status translated and "
        "the typed claim, or abstain if the case cannot be mapped faithfully."
    )
)
REFERENCE_FACT_INSTRUCTIONS = EXTRACT_INSTRUCTIONS + (
    " This is the independent reference-facts task. Review each supplied premise against the "
    "scenario and record a short reason for any necessary inference. There is no author answer "
    "or published task label in this packet."
)


class Response(FrozenModel):
    author: str = Field(min_length=1)
    packet_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(default="", max_length=2000)


class DirectResponse(Response):
    answer: Literal["entailment", "non_entailment", "abstain"]


class PolicyResponse(Response):
    module: PolicyModule | None = None
    status: Literal["translated", "abstain"]

    @model_validator(mode="after")
    def binding(self) -> PolicyResponse:
        if (self.status == "translated") != (self.module is not None):
            raise ValueError("A translated response requires one typed policy module")
        return self


class ClaimResponse(Response):
    claim: Claim | None = None
    status: Literal["translated", "abstain"]

    @model_validator(mode="after")
    def binding(self) -> ClaimResponse:
        if (self.status == "translated") != (self.claim is not None):
            raise ValueError("A translated response requires one typed claim")
        return self


class Attempt(FrozenModel):
    status: Literal["completed", "timeout", "transport_error", "interrupted", "missing"]
    author: str | None = None
    observed_model: str | None = None
    observed_reasoning: str | None = None
    elapsed_ms: int | None = Field(default=None, strict=True, ge=0)
    output_tokens: int | None = Field(default=None, strict=True, ge=0)
    input_tokens: int | None = Field(default=None, strict=True, ge=0)
    cached_input_tokens: int | None = Field(default=None, strict=True, ge=0)


@dataclass(frozen=True)
class Case:
    original_id: str
    section: str
    stem: str
    scenario: str
    question: str
    label: str


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()


def write(path: Path, value: object) -> str:
    raw = json_bytes(value)
    with path.open("xb") as stream:
        stream.write(raw)
    return digest(raw)


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate JSON keys")
    return result


def read_json(raw: bytes):
    return json.loads(raw, object_pairs_hook=unique_object)


def readable(block: str) -> str:
    return "\n".join(
        line.removeprefix("%").removeprefix(" ") for line in block.splitlines()
    ).strip()


def load_case(archive: tarfile.TarFile, original_id: str) -> Case:
    identity = CASE.fullmatch(original_id)
    source = read(archive, f"cases/{original_id}.pl").decode()
    text = TEXT.search(source)
    if identity is None or text is None:
        raise ValueError(f"Unexpected SARA entailment case format: {original_id}")
    scenario, question_and_label = (readable(block) for block in text.groups())
    question, label = question_and_label.rsplit(maxsplit=1)
    if not scenario or not question or label not in {"Entailment", "Contradiction"}:
        raise ValueError(f"Invalid SARA entailment case text: {original_id}")
    return Case(
        original_id,
        identity["section"],
        original_id.rsplit("_", 1)[0],
        scenario,
        question,
        label.lower(),
    )


def scenario_key(case: Case) -> str:
    return " ".join(normalize("NFC", case.scenario).split())


def build_groups(cases: list[Case]) -> list[list[Case]]:
    # A case connects its template and exact scenario buckets. Connected components
    # retain both links, including duplicates that cross a section or split.
    neighbors = defaultdict(list)
    for case in cases:
        neighbors["stem", case.stem].append(case)
        neighbors["scenario", scenario_key(case)].append(case)
    seen = set()
    groups = []
    for first in sorted(cases, key=lambda case: case.original_id):
        if first.original_id in seen:
            continue
        component = []
        remaining = [first]
        seen.add(first.original_id)
        while remaining:
            case = remaining.pop()
            component.append(case)
            for key in (("stem", case.stem), ("scenario", scenario_key(case))):
                for candidate in neighbors.pop(key, ()):
                    if candidate.original_id not in seen:
                        seen.add(candidate.original_id)
                        remaining.append(candidate)
        groups.append(sorted(component, key=lambda case: case.original_id))
    return groups


def family_order(section: str) -> int:
    return int(section)


def select(train: list[Case], test: list[Case]):
    train_ids = {case.original_id for case in train}
    test_ids = {case.original_id for case in test}
    groups = build_groups(train + test)
    eligible = defaultdict(list)
    exclusions = {}
    records = {}
    for component in groups:
        members = [case for case in component if case.original_id in test_ids]
        if not members:
            continue
        if any(case.original_id in train_ids for case in component):
            exclusions.update({case.original_id: "related_to_training" for case in members})
            continue
        group_id = "+".join(sorted({case.stem for case in members}))
        anchor = min((case.section for case in members), key=family_order)
        rank = digest(f"{PROTOCOL}:{group_id}".encode())
        eligible[anchor].append((rank, group_id, members))
        records[group_id] = {
            "anchor_section": anchor,
            "sha256_order": rank,
            "size": len(members),
            "members": [case.original_id for case in members],
        }

    pools = {
        section: deque(sorted(groups, key=lambda group: group[:2]))
        for section, groups in eligible.items()
    }
    selected = []
    accepted_groups = []
    while len(selected) < MAX_CASES and any(pools.values()):
        for section in sorted(pools, key=family_order):
            queue = pools[section]
            if not queue:
                continue
            _, group_id, members = queue.popleft()
            if len(selected) + len(members) <= MAX_CASES:
                selected.extend(members)
                accepted_groups.append(group_id)
            else:
                exclusions.update(
                    {case.original_id: "group_exceeds_remaining_capacity" for case in members}
                )
    for pending in pools.values():
        for _, _, members in pending:
            exclusions.update({case.original_id: "capacity_reached" for case in members})

    return selected, accepted_groups, records, exclusions


def load_sections(archive: tarfile.TarFile) -> dict[str, str]:
    sections = ("1", "2", "63", "68", "151", "152", "3301", "3306", "7703")
    return {
        section: read(archive, f"statutes/source/section{section}").decode() for section in sections
    }


def source_context(primary: str, sources: dict[str, str]) -> tuple[dict, dict]:
    graph = {section: set(CROSS_REFERENCE.findall(body)) for section, body in sources.items()}
    referenced = {primary}
    frontier = [primary]
    while frontier:
        section = frontier.pop()
        additions = (graph[section] & sources.keys()) - referenced
        referenced.update(additions)
        frontier.extend(sorted(additions, key=family_order))
    ordered = [primary, *sorted(referenced - {primary}, key=family_order)]
    included = {f"section{section}": sources[section] for section in ordered}
    outside = set().union(*(graph[section] for section in referenced)) - sources.keys()
    return included, {"sections": ordered, "unavailable_text_references": sorted(outside, key=int)}


def gate(qualification: Path) -> dict:
    names = ("summary.json", "manifest.json", "training.json", "controls.json")
    hashes = read_json((qualification / "sha256.json").read_bytes())
    inputs = {}
    for name in names:
        raw = (qualification / name).read_bytes()
        if digest(raw) != hashes[name]:
            raise ValueError(f"S1 qualification digest differs: {name}")
        inputs[name] = read_json(raw)
    summary, manifest = inputs["summary.json"], inputs["manifest.json"]
    if (
        manifest.get("release_sha256") != RELEASE_SHA256
        or manifest.get("protocol") != "sara-3.1-training-qualification-v1"
        or summary.get("qualified") is not True
        or summary.get("training_cases") != 10
        or summary.get("reference_matches") != 10
        or summary.get("benchmark_matches") != 10
        or summary.get("controls_passed") != 9
    ):
        raise ValueError("S2 requires the qualified ten-case SARA S1 receipt")
    return {name: hashes[name] for name in names}


def methods() -> dict:
    return {
        "direct": {
            "instructions": DIRECT_INSTRUCTIONS,
            "response_schema": DirectResponse.model_json_schema(),
        },
        "policy": {
            "instructions": POLICY_INSTRUCTIONS,
            "response_schema": PolicyResponse.model_json_schema(),
        },
        "extract": {
            "instructions": EXTRACT_INSTRUCTIONS,
            "response_schema": ClaimResponse.model_json_schema(),
        },
        "reference_facts": {
            "instructions": REFERENCE_FACT_INSTRUCTIONS,
            "response_schema": ClaimResponse.model_json_schema(),
        },
    }


def comparison_protocol() -> dict:
    return {
        "selection": {
            "maximum": MAX_CASES,
            "minimum_sections": 3,
            "minimum_for_comparison": MIN_STUDY_CASES,
            "numerical_cases": "exclude official tax_case entries without reading their bodies",
            "relatedness": "connect common case stems and identical NFC whitespace-normalized scenarios",
            "cross_split_groups": "exclude a test case when its group contains any official training case",
            "order": "ascending numeric anchor section each round; smallest group SHA-256 first",
            "hash": "SHA-256 of policyproof-sara-1: followed by sorted distinct stems joined with +",
            "capacity": "skip whole groups that do not fit; keep scanning other groups",
        },
        "scoring": {
            "denominator": "all selected cases in every arm",
            "label_projection": {
                "VALID": "entailment",
                "INVALID": "non_entailment",
                "SATISFIABLE_BUT_NOT_ENTAILED": "non_entailment",
            },
            "projection_requires_independent_validation": True,
            "reference_program": "original SWI-Prolog directives on selected official test cases",
            "reference_discrepancies": "preserve status and label; pause comparisons if unresolved",
            "separate_outcomes": [
                "missing",
                "invalid",
                "timeout",
                "abstain",
                "unmapped",
                "unknown",
                "wrong",
            ],
            "strata": [
                "primary_section",
                "exception",
                "numeric_threshold",
                "cross_reference",
            ],
            "stratum_rules": {
                "exception": "case text matches exception, except, exclusion, or suspend",
                "numeric_threshold": "case text contains a dollar amount or an explicit comparison term",
                "cross_reference": "case text names a supplied section outside its primary section",
                "classification": "fixed text markers; flags may overlap",
            },
            "report": "paired wins, losses, coverage, wrong answers, logical findings and controls",
            "reference_facts": "independent case-fact mappings evaluated against the same locked model",
        },
        "cost": {
            "denominators_per_section": [1, 5, 10, "all"],
            "case_order": "registered round-robin cohort order restricted to each primary section",
            "missing_prefix": "report unavailable when fewer cases exist",
            "report": "measured input, cached input, output, billed amount, elapsed and manual review",
            "setup": "charge every policy attempt exactly once per primary section and retain failures",
            "currency_gate": "require same-currency billed totals with full measured coverage",
        },
        "stopping": {
            "requires_comparison_scope": True,
            "minimum_sections_with_favorable_direction": 2,
            "correct_at_least_direct": True,
            "wrong_at_most_direct": True,
            "strict_correctness_gain_or_cost_saving_fraction": 0.2,
            "section_favorable": "correct at least as high and wrong at most as high, with a strict "
            "gain on either count or at least 20 percent fully metered monetary saving",
            "negative_result": "close comparison; a reference-facts-only gain is diagnostic",
        },
        "admission": {
            "one_independent_session_per_slot": True,
            "raw_response_preserved": True,
            "lock_all_policy_attempts_before_case_issue": True,
            "lock_case_responses_before_joining_custody": True,
            "uncaptured_usage": "unavailable",
            "output_allowance": "accepted only with known native output within the registered allowance",
        },
    }


def flags(case: Case, available: set[str]) -> dict:
    text = f"{case.scenario}\n{case.question}"
    return {
        "exception": bool(
            re.search(r"\b(?:exceptions?|except|exclusions?|suspend\w*)\b", text, re.I)
        ),
        "numeric_threshold": bool(
            re.search(
                r"\$\s*\d|\b(?:exceed\w*|at least|at most|greater than|less than)\b", text, re.I
            )
        ),
        "cross_reference": bool((set(CROSS_REFERENCE.findall(text)) & available) - {case.section}),
    }


def policy_id(section: str) -> str:
    return f"sara_s2_section{section}"


def freeze(archive: Path, qualification: Path, output: Path) -> dict:
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    s1 = gate(qualification)
    archive_bytes = archive.read_bytes()
    if digest(archive_bytes) != RELEASE_SHA256:
        raise ValueError("S2 requires the pinned SARA 3.1 archive")
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as bundle:
        official_train, official_test = (split(bundle, name) for name in ("train", "test"))
        split_hashes = {name: digest(read(bundle, f"splits/{name}")) for name in ("train", "test")}
        if set(official_train) & set(official_test):
            raise ValueError("Official SARA splits overlap")
        train = [
            load_case(bundle, case) for case in official_train if not case.startswith("tax_case_")
        ]
        test = [
            load_case(bundle, case) for case in official_test if not case.startswith("tax_case_")
        ]
        sources = load_sections(bundle)
    selected, group_order, records, exclusions = select(train, test)
    section_ids = sorted({case.section for case in selected}, key=family_order)
    if len(section_ids) < 3:
        raise ValueError("S2 needs at least three primary sections")
    policies = {section: source_context(section, sources) for section in section_ids}
    case_methods = methods()
    packet_cases = {}
    custody = {}
    for index, case in enumerate(selected, 1):
        slot = f"case-{index:03d}"
        packet_cases[slot] = {
            "case_id": slot,
            "policy_id": policy_id(case.section),
            "primary_section": case.section,
            "scenario": case.scenario,
            "question": case.question,
        }
        custody[slot] = {
            "official_id": case.original_id,
            "label": case.label,
            "section": case.section,
            "group_stem": case.stem,
            "strata": flags(case, sources.keys()),
        }

    excluded_numerical = sum(case.startswith("tax_case_") for case in official_test)
    related_excluded = sum(reason == "related_to_training" for reason in exclusions.values())
    assert len(test) == len(selected) + len(exclusions)
    summary = {
        "official_holdout_entailment_cases": len(test),
        "excluded_numerical": excluded_numerical,
        "excluded_train_related": related_excluded,
        "eligible": len(test) - related_excluded,
        "selected": len(selected),
        "selected_groups": len(group_order),
        "primary_sections": dict(Counter(case.section for case in selected)),
        "study_scope": "comparison" if len(selected) >= MIN_STUDY_CASES else "feasibility",
        "planned_slots": {
            "direct": len(selected),
            "policy": len(section_ids),
            "extract": len(selected),
            "reference_facts": len(selected),
            "reference_program": len(selected),
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".sara-holdout-") as temporary:
        stage = Path(temporary) / "cohort"
        stage.mkdir(mode=0o700)
        (stage / "policy-packets").mkdir()
        (stage / "operator").mkdir(mode=0o700)
        packet_hashes = {}
        for section, (statutes, context) in policies.items():
            module_id = policy_id(section)
            body = {
                "protocol": PROTOCOL,
                "role": "policy",
                "module_id": module_id,
                "primary_section": section,
                "source_document_ids": list(statutes),
                "source_context": context,
                "statutes": statutes,
                "settings": SETTINGS,
                **case_methods["policy"],
            }
            packet_hashes[module_id] = write(stage / "policy-packets" / f"{module_id}.json", body)
        private_hashes = {
            "cases": write(stage / "operator/cases.json", packet_cases),
            "custody": write(
                stage / "operator/custody.json",
                {
                    "archive_sha256": RELEASE_SHA256,
                    "protocol": PROTOCOL,
                    "cases": custody,
                },
            ),
            "selection": write(
                stage / "operator/selection.json",
                {
                    "protocol": PROTOCOL,
                    "archive_sha256": RELEASE_SHA256,
                    "selected_official_ids": [case.original_id for case in selected],
                    "group_order": group_order,
                    "eligible_groups": records,
                    "eligible_pool": [
                        {
                            "official_id": case.original_id,
                            "section": case.section,
                            "template": case.stem,
                        }
                        for case in test
                        if exclusions.get(case.original_id) != "related_to_training"
                    ],
                    "exclusions": exclusions
                    | {case: "numerical" for case in official_test if case.startswith("tax_case_")},
                    "official_split_sha256": split_hashes,
                },
            ),
        }
        receipt = {
            "protocol": PROTOCOL,
            "archive": {"url": RELEASE_URL, "sha256": RELEASE_SHA256},
            "s1_qualification": s1,
            "engine": {
                "policyproof": version("policyproof"),
                "z3": version("z3-solver"),
                "runner_sha256": digest(Path(__file__).read_bytes()),
            },
            "settings": SETTINGS,
            "protocol_rules": comparison_protocol(),
            "prompts_and_schemas": case_methods,
            "policy_packet_sha256": packet_hashes,
            "operator_sha256": private_hashes,
            "summary": summary,
        }
        write(stage / "manifest.json", receipt)
        stage.rename(output)
    return summary


def checked(path: Path, expected: str) -> dict:
    raw = path.read_bytes()
    if digest(raw) != expected:
        raise ValueError(f"Frozen input changed: {path.name}")
    return read_json(raw)


def frozen_manifest(root: Path, expected: str) -> dict:
    manifest = checked(root / "manifest.json", expected)
    if manifest["protocol"] != PROTOCOL or manifest["archive"]["sha256"] != RELEASE_SHA256:
        raise ValueError("Invalid S2 registration")
    if manifest["engine"] != {
        "policyproof": version("policyproof"),
        "z3": version("z3-solver"),
        "runner_sha256": digest(Path(__file__).read_bytes()),
    }:
        raise ValueError("Different S2 benchmark implementation or solver runtime")
    return manifest


def admitted_module(
    packet: dict,
    raw: bytes,
    packet_sha: str,
    attempt: Attempt,
) -> tuple[str, PolicyModule | None]:
    if (
        attempt.observed_model != SETTINGS["model"]
        or attempt.observed_reasoning != SETTINGS["reasoning"]
        or not attempt.author
        or attempt.elapsed_ms is None
        or attempt.elapsed_ms > 1_000 * SETTINGS["policy_timeout_seconds"]
        or attempt.output_tokens is None
        or attempt.output_tokens > SETTINGS["policy_output_budget_tokens"]
    ):
        raise ValueError("Unattested policy settings or exceeded author limits")
    response = PolicyResponse.model_validate(read_json(raw))
    if response.packet_sha256 != packet_sha or response.author != attempt.author:
        raise ValueError("Policy response does not match the registered packet and author")
    module = response.module
    if module is None:
        return "abstain", None
    sources = packet["statutes"]
    if (
        module.module_id != packet["module_id"]
        or set(module.source_document_ids) != sources.keys()
        or not module.rules
    ):
        raise ValueError("The policy module must use the registered module and statute IDs")
    for rule in module.rules:
        if not rule.provenance or any(
            ref.span_id not in sources or not 0 <= ref.start < ref.end <= len(sources[ref.span_id])
            for ref in rule.provenance
        ):
            raise ValueError(f"Missing or invalid statute span for rule {rule.rule_id}")
    compile_policy(module)
    return "accepted", module


def lock_policies(
    root: Path,
    manifest_sha: str,
    inbox: Path,
    attempts: Path,
    output: Path,
) -> dict:
    manifest = frozen_manifest(root, manifest_sha)
    raw_attempts = attempts.read_bytes()
    recorded = read_json(raw_attempts)
    expected = manifest["policy_packet_sha256"]
    if set(recorded) != expected.keys() or not inbox.is_dir():
        raise ValueError("Provide an inbox and one terminal record for every policy slot")
    terminal = {slot: Attempt.model_validate(record) for slot, record in recorded.items()}
    author_ids = [attempt.author for attempt in terminal.values() if attempt.author is not None]
    if len(author_ids) != len(set(author_ids)):
        raise ValueError("Each policy attempt requires a distinct isolated author session")

    slots = {}
    for slot, packet_sha in expected.items():
        packet = checked(root / "policy-packets" / f"{slot}.json", packet_sha)
        attempt = terminal[slot]
        row = {"attempt": attempt.model_dump(mode="json"), "status": attempt.status}
        response = inbox / f"{slot}.json"
        if response.is_file():
            raw = response.read_bytes()
            row.update({"raw_sha256": digest(raw), "raw_b64": base64.b64encode(raw).decode()})
            if attempt.status == "completed":
                try:
                    status, module = admitted_module(packet, raw, packet_sha, attempt)
                    row["status"] = status
                    if module is not None:
                        row["module"] = module.model_dump(mode="json")
                        row["module_sha256"] = digest(json_bytes(row["module"]))
                except (ArithmeticError, ValueError, TypeError, Z3Exception) as error:
                    row["status"] = "invalid"
                    row["reason"] = str(error)
        elif attempt.status == "completed":
            row["status"] = "missing"
        slots[slot] = row

    output.parent.mkdir(parents=True, exist_ok=True)
    receipt = {
        "protocol": PROTOCOL,
        "manifest_sha256": manifest_sha,
        "attempts_sha256": digest(raw_attempts),
        "slots": slots,
    }
    receipt_sha = write(output, receipt)
    return {
        "sha256": receipt_sha,
        "slots": dict(Counter(row["status"] for row in slots.values())),
    }


def issue(
    root: Path,
    manifest_sha: str,
    lock: Path,
    lock_sha: str,
    output: Path,
) -> dict:
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    manifest = frozen_manifest(root, manifest_sha)
    policies = checked(lock, lock_sha)
    expected = manifest["policy_packet_sha256"]
    if (
        policies["protocol"] != PROTOCOL
        or policies["manifest_sha256"] != manifest_sha
        or policies["slots"].keys() != expected.keys()
    ):
        raise ValueError("Policy lock and staged S2 cohort do not match")
    cases = checked(root / "operator/cases.json", manifest["operator_sha256"]["cases"])
    released = {
        slot: checked(root / "policy-packets" / f"{slot}.json", packet_sha)
        for slot, packet_sha in expected.items()
    }
    roles = ("direct", "extract", "reference_facts")
    packet_hashes = {role: {} for role in roles}
    blocked = {}
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".sara-issue-") as temporary:
        stage = Path(temporary) / "packets"
        stage.mkdir(mode=0o700)
        for role in roles:
            (stage / role).mkdir()
        for case_id, case in cases.items():
            slot = case["policy_id"]
            policy = policies["slots"][slot]
            source = released[slot]
            common = {
                **case,
                "protocol": PROTOCOL,
                "statutes": source["statutes"],
                "source_context": source["source_context"],
                "settings": manifest["settings"],
            }
            direct = {**common, "role": "direct", **manifest["prompts_and_schemas"]["direct"]}
            packet_hashes["direct"][case_id] = write(stage / "direct" / f"{case_id}.json", direct)
            if policy["status"] != "accepted":
                blocked[case_id] = policy["status"]
                continue
            for role in ("extract", "reference_facts"):
                facts = {
                    **common,
                    "role": role,
                    "policy_sha256": policy["module_sha256"],
                    "declarations": policy["module"]["declarations"],
                    **manifest["prompts_and_schemas"][role],
                }
                packet_hashes[role][case_id] = write(stage / role / f"{case_id}.json", facts)
        result = {
            "protocol": PROTOCOL,
            "manifest_sha256": manifest_sha,
            "policy_lock_sha256": lock_sha,
            "planned_cases": len(cases),
            "blocked_formal_cases": blocked,
            "packet_sha256": packet_hashes,
        }
        issuance_sha = write(stage / "issuance.json", result)
        stage.rename(output)
    return {
        "sha256": issuance_sha,
        "planned_cases": len(cases),
        "blocked_formal_cases": len(blocked),
        "issued": {role: len(hashes) for role, hashes in packet_hashes.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze_command = commands.add_parser("freeze")
    freeze_command.add_argument("--archive", required=True, type=Path)
    freeze_command.add_argument("--qualification", required=True, type=Path)
    freeze_command.add_argument("--output", required=True, type=Path)
    lock = commands.add_parser("lock-policies")
    lock.add_argument("cohort", type=Path)
    lock.add_argument("manifest_sha")
    lock.add_argument("inbox", type=Path)
    lock.add_argument("attempts", type=Path)
    lock.add_argument("output", type=Path)
    release = commands.add_parser("issue")
    release.add_argument("cohort", type=Path)
    release.add_argument("manifest_sha")
    release.add_argument("policy_lock", type=Path)
    release.add_argument("policy_lock_sha")
    release.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "freeze":
        summary = freeze(args.archive, args.qualification, args.output)
        summary["manifest_sha256"] = digest((args.output / "manifest.json").read_bytes())
    elif args.command == "lock-policies":
        summary = lock_policies(
            args.cohort, args.manifest_sha, args.inbox, args.attempts, args.output
        )
    else:
        summary = issue(
            args.cohort, args.manifest_sha, args.policy_lock, args.policy_lock_sha, args.output
        )
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
