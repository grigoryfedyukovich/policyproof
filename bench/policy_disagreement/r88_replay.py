"""Bind independent source readings to the R8.7 scope-check diagnostics."""

from __future__ import annotations

import argparse
from dataclasses import asdict, replace
from pathlib import Path

from app.dsl.ast import Expr

from . import r83fg_native as batches
from . import r84_panel as panel
from . import r85_composed as composed
from . import r86_run
from . import r86_transport as transport
from . import r87_trial as trial
from . import r88_context as ctx
from .authoring import parse_json, recover_json
from .r8_clauses import Match, matcher
from .study import digest, file_hash, read, stable, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r88-context-diagnostic-v1"
FLAGGED = ("account-state-09", "account-state-10")
SHARED = ("approval-state-06", "approval-state-14", "grant-routes-01")
SELECTION = FLAGGED + SHARED
SCOPE_CODE = "grant_bypasses_necessary_terms"
REVIEWERS = ("reviewer-1", "reviewer-2")


def profile(values):
    return tuple(values[name] for name in ctx.FIELDS)


def decision_table(domain, formula):
    return {
        profile(row): decision
        for row, decision in zip(
            domain.rows, domain.table(Expr.model_validate(formula)), strict=True
        )
    }


def condition(row):
    if (
        not isinstance(row, dict)
        or set(row) != {"quote", "terms"}
        or not isinstance(row["terms"], dict)
    ):
        raise ValueError("reading conditions require a quote and named Boolean terms")
    return ctx.Condition(row["quote"], tuple(sorted(row["terms"].items())))


def parse_reading(row, source, reviewer):
    if not isinstance(row, dict) or set(row) != {
        "name",
        "grants",
        "barriers",
        "grants_complete",
        "barriers_complete",
    }:
        raise ValueError("a source reading must declare its roles and completeness")
    if not isinstance(row["name"], str) or not row["name"].strip():
        raise ValueError("a source reading needs a name")
    grants, barriers = [], []
    if not isinstance(row["grants"], list) or not isinstance(row["barriers"], list):
        raise ValueError("reading grants and barriers must be lists")
    for grant in row["grants"]:
        if not isinstance(grant, dict) or grant.keys() != {"key", "when"}:
            raise ValueError("each grant needs a key and conditions")
        grants.append(ctx.Grant(grant["key"], condition(grant["when"])))
    for barrier in row["barriers"]:
        if (
            not isinstance(barrier, dict)
            or barrier.keys() != {"key", "when", "scope", "clearances"}
            or not isinstance(barrier["clearances"], list)
            or (
                barrier["scope"] is not None
                and (
                    not isinstance(barrier["scope"], list)
                    or any(not isinstance(key, str) for key in barrier["scope"])
                )
            )
        ):
            raise ValueError("each barrier needs a key, condition, scope and clearance list")
        scope = None if barrier["scope"] is None else tuple(barrier["scope"])
        barriers.append(
            ctx.Barrier(
                barrier["key"],
                condition(barrier["when"]),
                scope,
                tuple(condition(c) for c in barrier["clearances"]),
            )
        )
    reading = ctx.Reading(
        f"{reviewer}/{row['name']}",
        tuple(grants),
        tuple(barriers),
        row["grants_complete"],
        row["barriers_complete"],
    )
    reading.validate(source)
    return reading


def source_readings(responses, sources):
    result = {}
    for alias, source in sources.items():
        readings = []
        for reviewer, data in responses.items():
            row = data[alias]
            if (
                not isinstance(row, dict)
                or set(row) != {"readings", "note"}
                or not isinstance(row["readings"], list)
                or not 1 <= len(row["readings"]) <= 3
                or not isinstance(row["note"], str)
                or not row["note"].strip()
            ):
                raise ValueError("each source needs reviewed readings and a note")
            readings.extend(parse_reading(item, source, reviewer) for item in row["readings"])
        if len({reading.name for reading in readings}) != len(readings):
            raise ValueError("duplicate source reading names")
        result[alias] = tuple(readings)
    return result


def review_metadata(path, raw):
    runner = transport.transport()
    original = (path / "events.jsonl").read_bytes()
    cleaned, _ = transport.filter_notices(runner, original)
    events = runner.native_events(cleaned)
    sessions = [x["thread_id"] for x in events if x["type"] == "thread.started"]
    turns = [x["usage"] for x in events if x["type"] == "turn.completed"]
    items = [x["item"] for x in events if x["type"] == "item.completed"]
    replies = [x["text"].encode() for x in items if x["type"] == "agent_message"]
    if (
        len(sessions) != 1
        or len(turns) != 1
        or replies != [raw]
        or any(x["type"] not in ("agent_message", "reasoning") for x in items)
    ):
        raise ValueError("independent source review is not a single attested reply")
    journal = runner.native_events(runner.journal_for(sessions[0]))
    contexts = [row["payload"] for row in journal if row["type"] == "turn_context"]
    if (
        len(contexts) != 1
        or contexts[0]["model"] != runner.MODEL
        or contexts[0]["effort"] != runner.EFFORT
        or any(
            row["type"] == "response_item"
            and row["payload"].get("type")
            in {"function_call", "custom_tool_call", "web_search_call"}
            for row in journal
        )
    ):
        raise ValueError("source review settings or input isolation did not attest")
    return {
        "model": runner.MODEL,
        "effort": runner.EFFORT,
        "session": sessions[0],
        "events_sha256": digest(original),
        "usage": turns[0],
    }


def seal(root, r87, memo):
    study = r87 / "study"
    manifest, rows = trial.sealed(study)
    (available,) = panel.read_panel(Path(manifest["panel"]))
    aliases = {f"source-{i + 1:02d}": key for i, key in enumerate(SELECTION)}
    sources = {alias: available[key]["source"] for alias, key in aliases.items()}
    if (
        sources != read(memo / "sources.json")
        or aliases != read(memo / "identities.json")
        or {key for key, row in rows["sol"].items() if row["status"] == "flagged"} != set(FLAGGED)
    ):
        raise ValueError("source-only packets or scope review roster differ from the sealed trial")
    responses, evidence = {}, {}
    for reviewer in REVIEWERS:
        path = memo / f"{reviewer}-corrected"
        raw = (path / "response.json").read_bytes()
        prompt = (path / "prompt.txt").read_bytes()
        original = (memo / reviewer / "response.json").read_bytes()
        original_prompt = (memo / reviewer / "prompt.txt").read_bytes()
        source_bytes = (memo / "sources.json").read_bytes()
        if (
            not prompt.endswith(source_bytes)
            or not original_prompt.endswith(source_bytes)
            or b"Prior malformed copy:\n" + original + b"\n\nSource policies:\n" not in prompt
        ):
            raise ValueError("the reviewed prompt does not bind to its source-only packet")
        data = parse_json(recover_json(raw)[0])
        if data.keys() != sources.keys():
            raise ValueError("a reviewer omitted or added a source")
        responses[reviewer] = data
        for label, folder, message, instructions in (
            (reviewer, memo / reviewer, original, original_prompt),
            (f"{reviewer}-corrected", path, raw, prompt),
        ):
            evidence[label] = review_metadata(folder, message) | {
                "reply_sha256": digest(message),
                "prompt_sha256": digest(instructions),
            }
    if len({item["session"] for item in evidence.values()}) != len(evidence):
        raise ValueError("source reviewers must have independent sessions")
    source_readings(responses, sources)
    root.mkdir(mode=0o700)
    (root / "source-packet.json").write_bytes((memo / "sources.json").read_bytes())
    for label in evidence:
        for name, suffix in (
            ("response.json", "reply.json"),
            ("prompt.txt", "prompt.txt"),
            ("events.jsonl", "events.jsonl"),
        ):
            (root / f"{label}-{suffix}").write_bytes((memo / label / name).read_bytes())
    write(
        root / "readings.json",
        {
            "protocol": PROTOCOL,
            "r87": str(r87.resolve()),
            "identities": aliases,
            "sources": sources,
            "source_packet_sha256": file_hash(memo / "sources.json"),
            "responses": responses,
            "review_evidence": evidence,
            "parents": batches.fingerprint(
                [
                    study / "freeze.json",
                    study / "author-lock.json",
                    r87 / "score.json",
                    r87 / "shared-errors.json",
                    r87 / "source-replay.json",
                    Path(manifest["archive"]) / "study" / "policy-lock.json",
                    Path(__file__),
                    Path(__file__).with_name("r88_score.py"),
                    Path(ctx.__file__),
                ]
            ),
        },
    )


def old_flags(raw, row, domain):
    """Expand the first witness per old finding into all firing profiles."""
    raw_reply = composed.Reply.model_validate(parse_json(recover_json(raw)[0]))
    candidate = row.get("unchecked", {})
    if candidate.get("status") != "accepted":
        raise ValueError("only flags on otherwise executable candidates can be replayed")
    decision = domain.table(Expr.model_validate(candidate["formula"]))
    expanded = []
    for finding in row["findings"]:
        if finding["code"] != SCOPE_CODE:
            continue
        reading = raw_reply.meanings[finding["sentence"]]
        grant = reading.grants[finding["grant_index"]]
        granted = domain.table(matcher(grant))
        needed = domain.table(matcher(Match.model_validate(finding["necessary"])))
        matches = [
            index
            for index, (allows, applies, qualifies) in enumerate(
                zip(decision, granted, needed, strict=True)
            )
            if allows and applies and not qualifies
        ]
        if not matches or matches[0] != finding["profile_index"]:
            raise ValueError("the registered flag no longer reproduces")
        expanded.append(finding | {"all_profile_indices": matches})
    return expanded


def without_grants(reading, keys):
    barriers = []
    for barrier in reading.barriers:
        scope = barrier.scope
        if scope is None:
            barriers.append(barrier)
        else:
            remaining = tuple(key for key in scope if key not in keys)
            if remaining:
                barriers.append(replace(barrier, scope=remaining))
    return replace(
        reading,
        grants=tuple(g for g in reading.grants if g.key not in keys),
        barriers=tuple(barriers),
    )


def negative_controls(family, source, readings, candidate, flagged):
    results = []
    for reading in readings:
        if family == FLAGGED[0]:
            supported = ctx.audit(source, (reading,), candidate, flagged).flagged_profiles
            witness = next(
                (
                    w
                    for w in supported
                    if w.required is True
                    and dict(zip(ctx.FIELDS, w.profile, strict=True))["owner"]
                    and not dict(zip(ctx.FIELDS, w.profile, strict=True))["edit"]
                ),
                None,
            )
            if witness is None:
                continue
            owner_keys = {
                g.key
                for g in reading.grants
                if g.key in witness.surviving
                and dict(g.when.terms).get("owner") is True
                and "member" not in dict(g.when.terms)
            }
            if not owner_keys:
                continue
            revised = without_grants(reading, owner_keys)
            checked = ctx.audit(source, (revised,), candidate, (witness.profile,))
            results.append(
                {
                    "control": "remove_independent_owner_grant",
                    "reading": reading.name,
                    "removed": sorted(owner_keys),
                    "allowed": checked.flagged_profiles[0].required,
                    "witness": asdict(checked.flagged_profiles[0]),
                }
            )
        else:
            facts = dict.fromkeys(ctx.FIELDS, False) | {
                "restricted": True,
                "edit": True,
                "approved": True,
            }
            probe = profile(facts)
            changed = candidate | {probe: True}
            checked = ctx.audit(source, (reading,), changed, (probe,))
            results.append(
                {
                    "control": "approval_without_member_eligibility",
                    "reading": reading.name,
                    "allowed": checked.flagged_profiles[0].required,
                    "witness": asdict(checked.flagged_profiles[0]),
                }
            )
    return results


def bound_readings(root):
    stored = read(root / "readings.json")
    packet = root / "source-packet.json"
    source_bytes = packet.read_bytes()
    if stored["protocol"] != PROTOCOL or stored["parents"] != batches.fingerprint(
        stored["parents"]
    ):
        raise ValueError("registered baseline data changed")
    if digest(source_bytes) != stored["source_packet_sha256"] or read(packet) != stored["sources"]:
        raise ValueError("registered source packet changed")
    for reviewer, receipt in stored["review_evidence"].items():
        raw = (root / f"{reviewer}-reply.json").read_bytes()
        prompt = (root / f"{reviewer}-prompt.txt").read_bytes()
        if (
            digest(raw) != receipt["reply_sha256"]
            or digest(prompt) != receipt["prompt_sha256"]
            or not prompt.endswith(source_bytes)
            or file_hash(root / f"{reviewer}-events.jsonl") != receipt["events_sha256"]
        ):
            raise ValueError("source reviewer evidence changed")
    for reviewer in REVIEWERS:
        raw = (root / f"{reviewer}-corrected-reply.json").read_bytes()
        if parse_json(recover_json(raw)[0]) != stored["responses"][reviewer]:
            raise ValueError("registered reading no longer derives from its reviewed reply")
    return stored, source_readings(stored["responses"], stored["sources"])


def diagnose(root):
    stored, readings = bound_readings(root)
    study = Path(stored["r87"]) / "study"
    manifest, authors = trial.sealed(study)
    incumbent = r86_run.policy_lock(Path(manifest["archive"]) / "study")
    _, registrations = trial.registered(study)
    jobs = {job["task"]: job for job in registrations["sol"]}
    domain = cedar_domain()
    flags, shared = {}, {}
    for alias, family in stored["identities"].items():
        source = stored["sources"][alias]
        if family in FLAGGED:
            row = authors["sol"][family]
            folder = study / "sol" / trial.PHASE / "jobs" / jobs[family]["job_id"]
            raw = (folder / "first-message.bin").read_bytes()
            expanded = old_flags(raw, row, domain)
            indices = sorted({i for finding in expanded for i in finding["all_profile_indices"]})
            challenged = tuple(profile(domain.rows[i]) for i in indices)
            table = decision_table(domain, row["unchecked"]["formula"])
            result = ctx.audit(source, readings[alias], table, challenged)
            controls = negative_controls(family, source, readings[alias], table, challenged)
            flags[family] = {
                "reply_sha256": digest(raw),
                "packet_sha256": jobs[family]["packet_sha256"],
                "author": jobs[family]["author"],
                "candidate_sha256": digest(stable(row["unchecked"]["formula"])),
                "original_findings": row["findings"],
                "expanded_scope_findings": expanded,
                "challenged_profile_indices": indices,
                "source_audit": asdict(result),
                "negative_controls": controls,
                "may_admit": bool(expanded)
                and result.status == "explained"
                and len(expanded) == len(row["findings"]),
            }
        else:
            shared[family] = {
                arm: asdict(
                    ctx.audit(
                        source, readings[alias], decision_table(domain, rows[family]["formula"])
                    )
                )
                for arm, rows in (authors | {"incumbent": incumbent}).items()
                if rows[family]["status"] == "accepted"
            }
    write(
        root / "diagnostic.json",
        {
            "protocol": PROTOCOL,
            "readings_sha256": file_hash(root / "readings.json"),
            "flags": flags,
            "shared": shared,
        },
    )
    write(root / "diagnostic-lock.json", {"diagnostic_sha256": file_hash(root / "diagnostic.json")})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    register = actions.add_parser("seal")
    register.add_argument("root", type=Path)
    register.add_argument("r87", type=Path)
    register.add_argument("review_inbox", type=Path)
    run = actions.add_parser("diagnose")
    run.add_argument("root", type=Path)
    args = parser.parse_args()
    if args.action == "seal":
        seal(args.root, args.r87, args.review_inbox)
    else:
        diagnose(args.root)


if __name__ == "__main__":
    main()
