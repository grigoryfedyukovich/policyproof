"""Freeze the matched Cedar scope-check comparison before any trial replies."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path

from . import r7_transfer as native
from . import r84_panel as panel
from . import r85_source_checks as original
from . import r86_run, r87_trial
from . import r88_context as context
from . import r88_replay as replay
from . import r88c_panel as custody
from .r83fg_native import fingerprint
from .review_trial import CEDAR_VOCABULARY
from .study import file_hash, read, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r88c-paired-scope-v1"
SOURCE_INSTRUCTIONS = (
    "Interpret this synthetic policy from the supplied source only. Default deny. Return one "
    "JSON object with readings (one to three coherent readings) and note (a brief string). "
    "Each reading has name, grants, barriers, grants_complete and barriers_complete. "
    "A grant has key and when. A barrier has key, when, scope and clearances. "
    "Every when is a single JSON object with quote (a unique literal excerpt) and terms "
    "(an object of conjunctive named Boolean fields). Use separate grants for disjunction. "
    "Scope is null for a global barrier or a list of grant keys for a local barrier. "
    "Clearances are an array of condition objects with quote and terms. A clearance only "
    "removes its own barrier. It does not create a grant. Preserve action scopes, independent "
    "grants, true global prohibitions and account status conditions. Include competing complete "
    "readings when they are supported by the text. Mark incomplete evidence when necessary. "
    "Write no formula, truth table or invented source material."
)


def source_packet(source):
    return {"instructions": SOURCE_INSTRUCTIONS, "inputs": CEDAR_VOCABULARY, "source": source}


def prompts(sources, requests):
    author = r86_run.packet_index("author", r86_run.author_packets(sources))
    readers = r86_run.packet_index(
        "source", {key: source_packet(row["source"]) for key, row in sources.items()}
    )
    issued = r86_run.narrative_packets(sources, requests)
    narrative = {stage: r86_run.packet_index(stage, packets) for stage, packets in issued.items()}
    return {
        "author-sol": author,
        "author-luna": author,
        "reader-1": readers,
        "reader-2": readers,
        "mapping": narrative["mapping"],
        "mapping-retry": narrative["mapping-retry"],
        **{
            f"{stage}-{model}": narrative[stage]
            for stage in ("direct", "direct-retry")
            for model in r87_trial.MODELS
        },
    }


def settings():
    return {
        "protocol": PROTOCOL,
        "families": r86_run.FAMILIES,
        "narratives_per_family": r86_run.REQUESTS_PER_FAMILY,
        "profiles_per_family": 64,
        "reserved_profiles_per_family": 48,
        "models": r87_trial.MODELS,
        "native": native.SETTINGS,
        "retry_statuses": sorted(r86_run.core.FAILURES),
        "admission": {
            "primary_pair": "old and revised checks on the same saved Sol attempt",
            "comparative_author": "fresh Luna with the same source packet and decoding",
            "revised": "release only pure scope flags explained by both independent readings",
            "reader_rule": "one first reply each from two Luna readers of the source alone",
            "reader_routing": "eligible pure scope flags across either author; shared under pairing",
            "review_failures": "preserve flags when a reader fails or is missing",
            "no_repairs": "admitted formulas are the unchanged submitted candidates",
            "phase_order": "seal authors and source admission before releasing held-out narratives",
        },
        "scoring": {
            "primary": "paired exact admitted policies over all enrolled families",
            "fixed": "full and reserved profiles; count unavailable policies as unanswered",
            "regressions": (
                "report every newly admitted inexact policy and every additional false allow "
                "or denial with independent native Cedar replay"
            ),
            "narrative": (
                "route both arms using the same union mapping replies, retries and direct Luna "
                "fallbacks; preserve formal YES, NO and OPEN; report paired gains and losses"
            ),
            "secondary": "direct Sol, direct Luna, matched Luna authors, and author agreement",
            "cost": (
                "add blinded source-review usage to revised standalone cost; count shared "
                "observations once in research cost and report by family"
            ),
        },
    }


def code():
    return (
        r86_run.code()
        | r87_trial.code()
        | fingerprint(
            (Path(__file__), Path(custody.__file__), Path(replay.__file__), Path(context.__file__))
        )
    )


def freeze(root, panel_path):
    custody.verify_custody(panel_path)
    sources, requests = panel.read_panel(panel_path, narratives=True)
    if (
        len(sources) != r86_run.FAMILIES
        or sources.keys() != requests.keys()
        or any(len(rows) != r86_run.REQUESTS_PER_FAMILY for rows in requests.values())
    ):
        raise ValueError("scope comparison requires the complete untouched cohort")
    bindings = prompts(sources, requests)
    root.mkdir(mode=0o700)
    write(root / "prompt-lock.json", bindings)
    maximum_slots = {stage: len(index) for stage, index in bindings.items()}
    write(
        root / "freeze.json",
        {
            "config": settings(),
            "panel": str(panel_path.resolve()),
            "panel_sha256": file_hash(panel_path / "freeze.json"),
            "prompt_lock_sha256": file_hash(root / "prompt-lock.json"),
            "native_binary_sha256": file_hash(native.BINARY),
            "code": code(),
            "maximum_slots": maximum_slots,
            "maximum_admissible_output_tokens": sum(maximum_slots.values())
            * native.SETTINGS["output_tokens"],
        },
    )


def registered(root):
    record = read(root / "freeze.json")
    panel_path = Path(record["panel"])
    custody.verify_custody(panel_path)
    sources, requests = panel.read_panel(panel_path, narratives=True)
    bindings = read(root / "prompt-lock.json")
    if (
        record["config"] != settings()
        or record["code"] != code()
        or record["panel_sha256"] != file_hash(panel_path / "freeze.json")
        or record["prompt_lock_sha256"] != file_hash(root / "prompt-lock.json")
        or record["native_binary_sha256"] != file_hash(native.BINARY)
        or bindings != prompts(sources, requests)
        or record["maximum_slots"] != {stage: len(index) for stage, index in bindings.items()}
        or record["maximum_admissible_output_tokens"]
        != sum(map(len, bindings.values())) * native.SETTINGS["output_tokens"]
    ):
        raise ValueError("scope comparison registration changed")
    return record


def reviewable(row):
    return (
        row["status"] == "flagged"
        and row.get("unchecked", {}).get("status") == "accepted"
        and bool(row["findings"])
        and all(finding["code"] == replay.SCOPE_CODE for finding in row["findings"])
    )


def paired_admission(raw, issued, reader_replies):
    """Compare the original gate to the revised source-only release on one packet."""
    old = original.admit(raw, issued)
    new = old
    diagnostic = None
    if reviewable(old) and reader_replies.keys() == set(replay.REVIEWERS):
        try:
            readings = replay.source_readings(
                {key: {"policy": value} for key, value in reader_replies.items()},
                {"policy": issued["source"]},
            )["policy"]
        except ValueError as error:
            diagnostic = {"status": "invalid_reading", "error": str(error)}
        else:
            domain = cedar_domain()
            checked = replay.old_flags(raw, old, domain)
            indices = sorted({index for item in checked for index in item["all_profile_indices"]})
            unchanged = old["unchecked"]["formula"]
            result = context.audit(
                issued["source"],
                readings,
                replay.decision_table(domain, unchanged),
                tuple(replay.profile(domain.rows[index]) for index in indices),
            )
            diagnostic = {"challenged_profile_indices": indices, **asdict(result)}
            if result.status == "explained":
                new = old | {"status": "accepted", "formula": unchanged}
    return {"original": old, "revised": new, "source_audit": diagnostic}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("panel", type=Path)
    args = parser.parse_args()
    freeze(args.study, args.panel)
    registered(args.study)


if __name__ == "__main__":
    main()
