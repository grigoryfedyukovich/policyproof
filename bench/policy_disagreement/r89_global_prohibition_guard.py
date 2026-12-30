"""Check the final Cedar decision against recognized overriding prohibitions."""

from __future__ import annotations

import argparse
from pathlib import Path

from app.dsl.ast import Expr

from . import r89_scoped_source_guard_v2 as prior
from .study import read, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r89-global-prohibition-guard-v1"


def inspect(formula, prohibitions, waivers, inventory, *, protocol=PROTOCOL):
    """Enumerate the permitted profiles that match each source prohibition."""
    result = {
        "protocol": protocol,
        "status": "no_recognized_prohibition",
        "checks": [],
        "findings": [],
    }
    if not prohibitions:
        return result

    domain = cedar_domain()
    permitted = domain.table(Expr.model_validate(formula))
    unresolved = {
        action: sorted(
            {
                item["sentence"]
                for item in waivers
                if item["grant_sentence"] is None and action in item["actions"]
            }
        )
        for action in ("read", "edit")
    }
    for sentence, terms in prohibitions.items():
        checked, deferred, violations = [], [], []
        for index, facts in enumerate(domain.rows):
            if not all(facts[key] == value for key, value in terms.items()):
                continue
            action = "edit" if facts["edit"] else "read"
            if unresolved[action]:
                deferred.append(index)
            else:
                checked.append(index)
                if permitted[index]:
                    violations.append(index)
        result["checks"].append(
            {
                "sentence": sentence,
                "terms": terms,
                "checked_profiles": checked,
                "deferred_profiles": deferred,
                "violation_profiles": violations,
            }
        )
        if violations:
            result["findings"].append(
                {
                    "code": "global_prohibition_violated",
                    "sentence": sentence,
                    "source_span": inventory[sentence],
                    "prohibited_when": terms,
                    "profile_indices": violations,
                    "witness": domain.rows[violations[0]],
                }
            )
    if any(row["deferred_profiles"] for row in result["checks"]):
        result["deferred_waivers_by_action"] = {
            action: ids for action, ids in unresolved.items() if ids
        }
    result["status"] = (
        "violated"
        if result["findings"]
        else ("deferred" if "deferred_waivers_by_action" in result else "satisfied")
    )
    return result


def admit(raw, packet, *, recognize_prohibition=None, protocol=PROTOCOL):
    """Hold a compiled policy that permits a source-prohibited request."""
    base = prior.admit(raw, packet)
    candidate = base if base["status"] == "accepted" else base.get("unchecked", {})
    if "formula" not in candidate:
        return base | {"global_prohibition_guard": {"protocol": protocol, "status": "no_candidate"}}

    scope = base["scoped_source_guard_v2"]
    inventory = base["source_spans"]
    prohibitions = scope["overriding_prohibitions"].copy()
    if recognize_prohibition is not None:
        for sentence, span in inventory.items():
            if sentence not in prohibitions and (terms := recognize_prohibition(span["text"])):
                prohibitions[sentence] = terms

    report = inspect(
        candidate["formula"],
        prohibitions,
        [waiver for waiver in scope["possible_waivers"] if waiver["sentence"] not in prohibitions],
        inventory,
        protocol=protocol,
    )
    result = base | {"global_prohibition_guard": report}
    if not report["findings"]:
        return result
    if base["status"] == "accepted":
        result["unchecked"] = {"status": "accepted", "formula": result.pop("formula")}
    return result | {"status": "flagged", "findings": [*base["findings"], *report["findings"]]}


def main(admission=admit):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("reply", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, admission(args.reply.read_bytes(), read(args.packet)))


if __name__ == "__main__":
    main()
