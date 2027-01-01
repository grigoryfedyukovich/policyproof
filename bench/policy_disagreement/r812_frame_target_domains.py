"""Enumerate Cedar bindings with source-evidenced exact target groups."""

from __future__ import annotations

from . import r88_reader_contract as reader
from . import r89_scoped_author as scoped
from . import r89_source_alternatives as legacy
from .mutations import expr_data
from .study import digest
from .witness import cedar_domain


def checked_pins(frame, required_targets, grants, barriers):
    if required_targets.keys() - frame.references.keys():
        raise ValueError("exact target set names an unissued reference")
    pins = {}
    for key, targets in required_targets.items():
        namespace = grants if frame.references[key].kind == "grant" else barriers
        if not targets or len(targets) != len(set(targets)):
            raise ValueError(f"exact target set must contain distinct rules: {key}")
        if set(targets) - namespace.keys():
            raise ValueError(f"exact target set contains an unissued rule: {key}")
        pins[key] = tuple(sorted(targets))
    return pins


def restrict(groups, pins):
    for key, options in groups:
        if key in pins:
            required = pins[key]
            options = [required] if required in options else []
        yield key, options


def enumerate_readings(
    source: str,
    frame: legacy.SourceFrame,
    required_targets: dict[str, tuple[str, ...]],
    *,
    limit: int = legacy.MAX_ASSIGNMENTS,
) -> dict:
    """Apply exact groups before searching and keep the legacy decision-class format."""
    if not required_targets:
        return legacy.enumerate_readings(source, frame, limit=limit)
    if type(limit) is not int or not 1 <= limit <= legacy.MAX_ASSIGNMENTS:
        raise ValueError("invalid target enumeration limit")
    inventory = reader.sentence_inventory(source)
    grants, barriers = legacy.indexed(frame.grants), legacy.indexed(frame.barriers)
    missing = legacy.validate(frame, inventory, grants, barriers)
    pins = checked_pins(frame, required_targets, grants, barriers)
    result = {
        "protocol": legacy.PROTOCOL,
        "source_sha256": digest(source.encode()),
        "limit": limit,
        "searched": 0,
        "missing_sentences": missing,
        "unresolved": frame.unresolved,
        "exclusions": {},
        "incompatible_assignments": [],
        "alternatives": {},
    }
    if missing or frame.unresolved:
        return result | {"status": "incomplete"}

    grant_profiles, barrier_profiles, scope_refs, waiver_refs = legacy.target_options(
        frame, grants, barriers, result
    )
    scopes = list(restrict(scope_refs, pins))
    waiver_options = (
        (
            key,
            list(legacy.choices(sorted(barriers.keys() - ref.excludes.keys()), ref.single_target)),
        )
        for key, ref in waiver_refs
    )
    waivers = list(restrict(waiver_options, pins))
    if any(not options for _, options in (*scopes, *waivers)):
        return result | {"status": "empty"}

    labels = "\n".join(map(reader.anchor, inventory))
    domain = cedar_domain()
    for scope_binding in legacy.assignments(scopes):
        for waiver_binding in legacy.assignments(waivers):
            if result["searched"] == limit:
                return result | {"status": "truncated"}
            result["searched"] += 1
            bindings = scope_binding | waiver_binding
            reading, reasons = legacy.materialize(
                frame,
                grants,
                barriers,
                scope_binding,
                waiver_binding,
                grant_profiles,
                barrier_profiles,
            )
            if reading is None:
                result["incompatible_assignments"].append(
                    {"bindings": bindings, "reasons": reasons}
                )
                continue
            compiled = scoped.compose(
                reader.compile_reading(reading, reading.name, inventory, labels)
            )
            vector = "".join("1" if allow else "0" for allow in domain.table(compiled))
            alternative = result["alternatives"].setdefault(
                vector, {"formula": expr_data(compiled), "readings": []}
            )
            alternative["readings"].append(
                {"bindings": bindings, "reading": reading.model_dump(mode="json")}
            )
    return result | {"status": "complete" if result["alternatives"] else "empty"}
