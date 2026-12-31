"""Diagnose legacy source frames without changing their validation or meaning."""

from __future__ import annotations

from collections import Counter, defaultdict
from math import prod

from . import r88_reader_contract as reader
from . import r89_source_alternatives as targets

UNSAFE_TOPOLOGY = {
    "duplicate_rule_key",
    "reserved_rule_key",
    "cross_kind_rule_key",
    "unused_reference",
    "wrong_reference_kind",
    "mixed_reference_kinds",
    "missing_reference_declaration",
    "invalid_exclusion_target",
    "empty_rule_set",
}


def _citation_fields(frame):
    """Yield each independent citation field and its legacy coverage role."""
    for name in ("grants", "barriers", "waivers"):
        for index, rule in enumerate(getattr(frame, name)):
            yield [name, index, "when", "sentence_ids"], rule.when.sentence_ids, True
            if name == "barriers" and isinstance(rule.scope, reader.GlobalScope):
                yield [name, index, "scope", "sentence_ids"], rule.scope.sentence_ids, True
    for key, reference in frame.references.items():
        prefix = ["references", key]
        yield [*prefix, "sentence_ids"], reference.sentence_ids, True
        if reference.single_target is not None:
            yield (
                [*prefix, "single_target", "sentence_ids"],
                reference.single_target.sentence_ids,
                False,
            )
        for excluded, proof in reference.excludes.items():
            yield [*prefix, "excludes", excluded, "sentence_ids"], proof.sentence_ids, False


def _finding(kind, path, **details):
    return {"kind": kind, "path": path, **details}


def _keys(frame):
    namespaces = {}
    findings = []
    for label, rows in (("grants", frame.grants), ("barriers", frame.barriers)):
        locations = defaultdict(list)
        for index, row in enumerate(rows):
            locations[row.key].append([label, index, "key"])
        namespaces[label] = locations
        for key, sites in locations.items():
            if len(sites) > 1:
                findings.append(_finding("duplicate_rule_key", [label], key=key, sites=sites))
            if key == targets.GLOBAL:
                findings.append(_finding("reserved_rule_key", [label], key=key, sites=sites))
    grants, barriers = namespaces["grants"], namespaces["barriers"]
    for key in sorted(grants.keys() & barriers.keys()):
        findings.append(
            _finding("cross_kind_rule_key", [], key=key, sites=[*grants[key], *barriers[key]])
        )
    if not grants and not barriers:
        findings.append(_finding("empty_rule_set", []))
    return findings, set(grants), set(barriers)


def _reference_graph(frame):
    uses = defaultdict(list)
    for index, rule in enumerate(frame.barriers):
        if isinstance(rule.scope, targets.LocalScope):
            uses[rule.scope.reference].append(
                {
                    "path": ["barriers", index, "scope", "reference"],
                    "required_kind": "grant",
                    "rule_key": rule.key,
                    "rule_sentence_ids": list(rule.when.sentence_ids),
                }
            )
    for index, waiver in enumerate(frame.waivers):
        uses[waiver.reference].append(
            {
                "path": ["waivers", index, "reference"],
                "required_kind": "barrier",
                "rule_sentence_ids": list(waiver.when.sentence_ids),
            }
        )
    graph = {}
    for key in sorted(frame.references.keys() | uses.keys()):
        declaration = frame.references.get(key)
        sites = uses.get(key, [])
        graph[key] = {
            "declared_kind": declaration.kind if declaration is not None else None,
            "required_kinds": sorted({site["required_kind"] for site in sites}),
            "sites": sites,
            "declaration": declaration.model_dump(mode="json") if declaration is not None else None,
        }
    return graph


def _reference_findings(graph, grants, barriers):
    findings = []
    allowed = {"grant": grants | {targets.GLOBAL}, "barrier": barriers}
    for key, entry in graph.items():
        path = ["references", key]
        declared = entry["declared_kind"]
        required = entry["required_kinds"]
        if declared is None:
            findings.append(
                _finding("missing_reference_declaration", path, reference=key, sites=entry["sites"])
            )
        if len(required) > 1:
            findings.append(
                _finding(
                    "mixed_reference_kinds",
                    path,
                    reference=key,
                    declared_kind=declared,
                    required_kinds=required,
                )
            )
        if declared is None:
            continue
        if not required:
            findings.append(
                _finding("unused_reference", path, reference=key, declared_kind=declared)
            )
        elif len(required) == 1 and [declared] != required:
            findings.append(
                _finding(
                    "wrong_reference_kind",
                    path,
                    reference=key,
                    declared_kind=declared,
                    required_kind=required[0],
                )
            )
        for excluded in sorted(entry["declaration"]["excludes"].keys() - allowed[declared]):
            findings.append(
                _finding(
                    "invalid_exclusion_target",
                    [*path, "excludes", excluded],
                    reference=key,
                    target=excluded,
                    required_kind=declared,
                    issued_as=sorted(kind for kind, ids in allowed.items() if excluded in ids),
                )
            )
    return findings


def _binding_domains(frame):
    """Read the legacy enumerator's domains before joint waiver compatibility checks."""
    grants, barriers = targets.indexed(frame.grants), targets.indexed(frame.barriers)
    details = {"exclusions": {}}
    _, _, scopes, waivers = targets.target_options(frame, grants, barriers, details)
    domains = {}
    for key, options in scopes:
        domains[key] = {
            "kind": "grant",
            "targets": sorted(
                {grant for option in options if option is not None for grant in option}
            ),
            "includes_global": None in options,
            "assignments": len(options),
            "exclusions": details["exclusions"][key],
        }
    for key, reference in waivers:
        eligible = sorted(barriers.keys() - details["exclusions"][key].keys())
        domains[key] = {
            "kind": "barrier",
            "targets": eligible,
            "includes_global": False,
            "assignments": len(list(targets.choices(eligible, reference.single_target))),
            "exclusions": details["exclusions"][key],
        }
    return domains


def inspect(frame, inventory):
    """Return every independent finding in a typed legacy frame as JSON-ready data."""
    findings, grants, barriers = _keys(frame)
    graph = _reference_graph(frame)
    findings.extend(_reference_findings(graph, grants, barriers))
    covered = set(reader.host_notes(inventory))
    for path, ids, operative in _citation_fields(frame):
        for key, count in Counter(ids).items():
            if count > 1:
                findings.append(
                    _finding("duplicate_citation", path, sentence_id=key, occurrences=count)
                )
            if key not in inventory:
                findings.append(_finding("unknown_sentence_id", path, sentence_id=key))
        if operative:
            covered.update(ids)
    for key, note in frame.unresolved.items():
        path = ["unresolved", key]
        findings.append(_finding("unresolved_source", path, sentence_id=key, note=note))
        if key not in inventory:
            findings.append(_finding("unknown_sentence_id", path, sentence_id=key))
    missing = sorted(inventory.keys() - covered - frame.unresolved.keys())
    findings.extend(_finding("missing_source_coverage", [], sentence_id=key) for key in missing)
    domains = None
    if UNSAFE_TOPOLOGY.isdisjoint(row["kind"] for row in findings):
        domains = _binding_domains(frame)
    return {
        "findings": findings,
        "references": graph,
        "missing_sentences": missing,
        "unresolved": dict(frame.unresolved),
        "binding_domains": domains,
    }


def deduplicate(frame):
    """Normalize repeated IDs inside each field without altering its role or first anchor."""
    changes = []
    for path, ids, _ in _citation_fields(frame):
        unique = tuple(dict.fromkeys(ids))
        if unique != ids:
            changes.append({"path": path, "before": list(ids), "after": list(unique)})
    if not changes:
        return frame, changes
    payload = frame.model_dump(mode="python")
    for change in changes:
        path = change["path"]
        parent = payload
        for part in path[:-1]:
            parent = parent[part]
        parent[path[-1]] = tuple(change["after"])
    return targets.SourceFrame.model_validate(payload), changes


def binding_summary(inspection, enumeration):
    """Distinguish empty individual domains from failure after combining assignments."""
    domains = inspection["binding_domains"]
    blocked = (
        None
        if domains is None
        else [key for key, domain in sorted(domains.items()) if domain["assignments"] == 0]
    )
    incompatibilities = enumeration.get("incompatible_assignments", [])
    reasons = Counter(
        (reason["reference"], reason["target"], reason["reason"])
        for assignment in incompatibilities
        for reason in assignment["reasons"]
    )
    status = enumeration["status"]
    cause = None
    if status == "empty":
        if blocked:
            cause = "empty_target_domains"
        elif incompatibilities and len(incompatibilities) == enumeration.get("searched"):
            cause = "jointly_incompatible_assignments"
        else:
            cause = "undetermined"
    return {
        "status": status,
        "empty_cause": cause,
        "empty_domains": blocked,
        "raw_assignments": None
        if domains is None
        else prod(row["assignments"] for row in domains.values()),
        "searched": enumeration.get("searched"),
        "incompatible_assignments": len(incompatibilities),
        "incompatibilities": [
            {"reference": key, "target": target, "reason": reason, "count": count}
            for (key, target, reason), count in sorted(reasons.items())
        ],
    }
