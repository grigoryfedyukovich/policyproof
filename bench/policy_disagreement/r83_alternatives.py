"""Expand clause meaning and attachment hypotheses using frozen source text."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path

from app.dsl.ast import Expr

from . import r83_portfolio as portfolio
from . import r83_recovery as recovery
from .r8_clauses import Attachment, LocalRule, Match, Reading, matcher, sentences
from .r8_synthesis import consensus, enumerate_family
from .scope import REQUIRES_COMBINATION, REQUIRES_ROLE
from .study import file_hash, read, stable, write
from .witness import cedar_domain

MAX_ADDITIONS = 3
ROLE = {"ownership": "owner", "membership": "member"}
BRANCH_CUE = {
    "Temporary approval selects a different set of grants.",
    "Use only the grants for the actual approval state.",
}
SUSPENSION_READ = {
    "Only an approved unrestricted read by a member can retain permission during suspension.": {
        "approved": True,
        "restricted": False,
        "member": True,
    },
    "During suspension, only an approved read of an unrestricted document can retain a grant.": {
        "approved": True,
        "restricted": False,
    },
}


def match(action, *groups):
    return Match(action=action, groups=groups)


def forbid(action, groups, unless=()):
    return LocalRule(effect="forbid", when=match(action, *groups), unless=unless)


def reading(reason, *rules, attachments=()):
    return Reading(rules=rules, attachments=attachments, reason=reason)


def explicitly_approval_split(anchor, inventory, choices):
    paragraph = inventory[anchor].paragraph
    expected_states = {"Without approval,": False, "With approval,": True}
    found = set()
    for key, sentence in inventory.items():
        if sentence.paragraph != paragraph:
            continue
        for prefix, approved in expected_states.items():
            if not sentence.text.startswith(prefix):
                continue
            alternatives = choices[key].get("readings", [])
            if not alternatives:
                continue
            permits = [
                [rule for rule in item["rules"] if rule["effect"] == "permit"]
                for item in alternatives
            ]
            if all(
                option
                and all(
                    group.get("approved") is approved
                    for rule in option
                    for group in rule["when"]["groups"]
                )
                for option in permits
            ):
                found.add(approved)
    return found == {False, True}


def scoped_interpretations(text):
    """Derive candidate readings of explicit requirement and exception wording."""
    if captured := REQUIRES_ROLE.fullmatch(text):
        category, role, activity = captured.groups()
        action = {"reading": "read", "editing": "edit"}[activity]
        yield (
            "document_action_role_requirement",
            reading(
                "The named role is required for this action and document category.",
                forbid(action, ({"restricted": category == "restricted", role: False},)),
            ),
        )
    if captured := REQUIRES_COMBINATION.fullmatch(text):
        category, action, role, partner = captured.groups()
        scope = {"restricted": category == "restricted"}
        either = match(action, {ROLE[role]: True}, {ROLE[partner]: True, "approved": True})
        yield (
            "required_disjunction",
            reading(
                "The stated alternatives are sufficient to pass this necessary condition.",
                forbid(action, (scope,), (either,)),
            ),
        )
    if text in SUSPENSION_READ:
        permitted = match("read", SUSPENSION_READ[text])
        for action in ("any", "read"):
            yield (
                f"suspension_{action}_scope",
                reading(
                    "Apply the stated read exception to the suspension restriction.",
                    forbid(action, ({"suspended": True},), (permitted,)),
                ),
            )
    if (
        text
        == "A suspended requester can retain an existing grant for reading only if they own the document."
    ):
        yield (
            "suspension_retained_grant",
            reading(
                "Reading with ownership is the only grant that survives suspension.",
                forbid("any", ({"suspended": True},), (match("read", {"owner": True}),)),
            ),
        )
    if (
        text
        == "Reading by a suspended requester requires an existing grant and either ownership or approval."
    ):
        for label, groups in (
            ("inclusive", ({"owner": True}, {"approved": True})),
            ("exclusive", ({"owner": True, "approved": False}, {"owner": False, "approved": True})),
        ):
            yield (
                f"retained_read_{label}",
                reading(
                    f"The existing read grant survives an {label} reading of either condition.",
                    forbid("read", ({"suspended": True},), (match("read", *groups),)),
                ),
            )
    if (
        text
        == "Unrestricted reading is still available during suspension when temporary approval is present and the ordinary reading requirement is met."
    ):
        yield (
            "unrestricted_read_retention",
            reading(
                "Approval lifts the local suspension restriction on existing unrestricted reads.",
                forbid("read", ({"suspended": True, "restricted": False, "approved": False},)),
            ),
        )
    if (
        text
        == "A suspended requester may use a qualifying read grant only on a restricted document they own and have approval for."
    ):
        yield (
            "restricted_read_retention",
            reading(
                "The stated conditions constrain existing reads by suspended requesters.",
                forbid(
                    "read",
                    ({"suspended": True},),
                    (match("read", {"restricted": True, "owner": True, "approved": True}),),
                ),
            ),
        )
    if text == "A restricted file may be edited only with approval, even by its owner.":
        yield (
            "approval_as_requirement",
            reading(
                "Approval is required for restricted edits under another grant.",
                forbid("edit", ({"restricted": True, "approved": False},)),
            ),
        )
    if text == "Restricted documents deny editing and allow reading only for an approved member.":
        yield (
            "restricted_permissions_as_requirements",
            reading(
                "The restriction forbids edits and limits existing read grants to approved members.",
                forbid("edit", ({"restricted": True},)),
                forbid(
                    "read",
                    ({"restricted": True},),
                    (match("read", {"member": True, "approved": True}),),
                ),
            ),
        )


def local_scope_changes(text, original):
    if re.match(r"Suspension (?:blocks|cancels|denies|forbids)\b", text):
        scoped = tuple(
            rule.model_copy(
                update={
                    "when": match(
                        rule.when.action,
                        *(group | {"suspended": True} for group in rule.when.groups),
                    )
                }
            )
            if rule.effect == "forbid"
            and all("suspended" not in group for group in rule.when.groups)
            else rule
            for rule in original.rules
        )
        if scoped != original.rules:
            yield (
                "bound_suspension_override",
                original.model_copy(
                    update={
                        "rules": scoped,
                        "reason": "The named suspension condition scopes its overriding denial.",
                    }
                ),
            )
        if " except " in text.lower():
            denies = tuple(rule for rule in original.rules if rule.effect == "forbid")
            exception_matches = tuple(
                rule.when for rule in original.rules if rule.effect == "permit" and not rule.unless
            )
            if (
                len(denies) == 1
                and exception_matches
                and len(denies) + len(exception_matches) == len(original.rules)
            ):
                denial = denies[0]
                exceptions = tuple(
                    dict.fromkeys(
                        stable(item.model_dump(mode="json"))
                        for item in (*denial.unless, *exception_matches)
                    )
                )
                if len(exceptions) <= 4:
                    replaced = denial.model_copy(
                        update={"unless": tuple(Match.model_validate_json(x) for x in exceptions)}
                    )
                    yield (
                        "exception_inherits_grant",
                        original.model_copy(
                            update={
                                "rules": (replaced,),
                                "reason": "The except clause only qualifies the preceding denial.",
                            }
                        ),
                    )
    if (
        scope := re.match(r"On an? (restricted|unrestricted) document,", text)
    ) and ", and deny " in text:
        qualified = tuple(
            rule.model_copy(
                update={
                    "when": match(
                        rule.when.action,
                        *(
                            group | {"restricted": scope[1] == "restricted"}
                            for group in rule.when.groups
                        ),
                    )
                }
            )
            if rule.effect == "forbid"
            and all("restricted" not in group for group in rule.when.groups)
            else rule
            for rule in original.rules
        )
        if qualified != original.rules:
            yield (
                "shared_sentence_prefix",
                original.model_copy(
                    update={
                        "rules": qualified,
                        "reason": "The leading document scope applies to both coordinated denials.",
                    }
                ),
            )


def attachment_changes(anchor, inventory, captured):
    sentence = inventory[anchor]
    phrase = re.fullmatch(
        r"The exception for (reading|editing) by a member who owns the document requires approval\.",
        sentence.text,
    )
    if phrase is None:
        return
    action = "read" if phrase[1] == "reading" else "edit"
    exception = match(action, {"member": True, "owner": True, "approved": True})
    possible = {}
    for key, other in inventory.items():
        if other.paragraph != sentence.paragraph or other.span.end > sentence.span.start:
            continue
        if not re.search(r"\b(?:denied|deny|forbid\w*)\b", other.text, re.I):
            continue
        for option in captured.get(key, {}).get("readings", ()):
            for rule in option["rules"]:
                if rule["effect"] == "forbid" and rule["when"]["action"] in ("any", action):
                    where = rule["when"]["action"]
                    possible[key, where] = Attachment(
                        target_sentence=key,
                        target_effect="forbid",
                        target_action=where,
                        exception=exception,
                    )
    for target in possible.values():
        yield (
            "exception_targets_restriction",
            reading(
                "Approval limits an exception to the nearby denial.",
                attachments=(target,),
            ),
        )
    if 1 < len(possible) <= 4:
        yield (
            "exception_targets_all_linked_restrictions",
            reading(
                "The stated exception may qualify the compatible denials in the same passage.",
                attachments=tuple(possible.values()),
            ),
        )


def semantic_key(item):
    return stable(item.model_dump(mode="json", exclude={"reason"}))


def complete_literal_requirements(source, parent, domain):
    """Fill a timeout only when the source matches a closed, unambiguous requirement."""
    inventory = sentences(source)
    completions = {}
    for anchor, outcome in parent["missing"].items():
        if outcome != "timeout":
            continue
        for name, item in scoped_interpretations(inventory[anchor].text):
            if name == "document_action_role_requirement":
                completions[anchor] = {
                    "status": "interpreted",
                    "readings": [item.model_dump(mode="json")],
                    "origin": name,
                }
    if not completions:
        return parent, {}
    choices = recovery.merge_recovered(parent, completions)
    return enumerate_family(source, choices, domain), {
        key: item["origin"] for key, item in completions.items()
    }


def expand_family(source, parent, domain):
    if not parent["candidates"]:
        return parent, {"added": {}, "new_behaviors": 0, "witness": None}
    inventory = sentences(source)
    expanded = dict(parent["choices"])
    added = {}
    for key in parent["choice_order"]:
        current = expanded[key]
        originals = tuple(Reading.model_validate(item) for item in current["readings"])
        seen = {semantic_key(item) for item in originals}
        recorded = []
        text = inventory[key].text
        options = list(scoped_interpretations(text))
        options += list(attachment_changes(key, inventory, parent["choices"]))
        options += [option for item in originals for option in local_scope_changes(text, item)]
        if text in BRANCH_CUE and explicitly_approval_split(key, inventory, parent["choices"]):
            options.append(
                (
                    "approval_branch_connective",
                    reading(
                        "The neighboring typed grants already partition the approval states.",
                        forbid("any", ({},), (match("any", {}),)),
                    ),
                )
            )
        for operator, alternative in options:
            identity = semantic_key(alternative)
            if identity in seen:
                continue
            seen.add(identity)
            recorded.append((operator, alternative))
            if len(recorded) == MAX_ADDITIONS:
                break
        if recorded:
            added[key] = [operator for operator, _ in recorded]
            expanded[key] = current | {
                "readings": current["readings"]
                + [item.model_dump(mode="json") for _, item in recorded],
            }
    if not added:
        return parent, {"added": {}, "new_behaviors": 0, "witness": None}
    result = enumerate_family(source, expanded, domain)
    prior = {row["vector"]: row for row in parent["candidates"]}
    fresh = {row["vector"]: row for row in result["candidates"]}
    combined = []
    for vector, old in prior.items():
        old_choices = old["interpretation_combinations"]
        more = fresh.get(vector, {}).get("interpretation_combinations", [])
        old_seen = {tuple(indices) for indices in old_choices}
        combined.append(
            old
            | {
                "interpretation_combinations": old_choices
                + [indices for indices in more if tuple(indices) not in old_seen],
            }
        )
    new = [row for vector, row in fresh.items() if vector not in prior]
    combined.extend(new)
    witness = None
    if new:
        selected = Expr.model_validate(prior[parent["selected"]]["representative"])
        alternative = Expr.model_validate(new[0]["representative"])
        witness = domain.compare(selected, alternative)
        if witness["status"] not in ("distinguished", "unknown"):
            raise ValueError("new finite behavior lacked an SMT disagreement")
    return result | {"candidates": combined, "selected": parent["selected"]}, {
        "added": added,
        "new_behaviors": len(new),
        "witness": witness,
    }


def rule_trace(row, domain):
    """Build a label-blind map from every profile to its active source rules."""
    candidate = next(
        (item for item in row["candidates"] if item["vector"] == row["selected"]), None
    )
    if candidate is None:
        return []
    choices = {
        anchor: Reading.model_validate(row["choices"][anchor]["readings"][index])
        for anchor, index in zip(
            row["choice_order"], candidate["interpretation_combinations"][0], strict=True
        )
    }
    rules = [(anchor, rule) for anchor, chosen in choices.items() for rule in chosen.rules]
    links = {
        (anchor, branch, effect): [
            item.exception
            for chosen in choices.values()
            for item in chosen.attachments
            if (item.target_sentence, item.target_action, item.target_effect)
            == (anchor, branch, effect)
        ]
        for anchor, rule in rules
        for branch, effect in [(rule.when.action, rule.effect)]
    }
    traces = [{"permit": [], "forbid": [], "excepted": []} for _ in domain.rows]
    for anchor, rule in rules:
        applicable = domain.table(matcher(rule.when))
        exceptions = rule.unless + tuple(links[(anchor, rule.when.action, rule.effect)])
        excepted = [domain.table(matcher(item)) for item in exceptions]
        for index, active in enumerate(applicable):
            if active:
                label = "excepted" if any(table[index] for table in excepted) else rule.effect
                traces[index][label].append(anchor)
    return traces


def diagnose_unanimous(archives, catalog, original, domain):
    references = {key: read(root / "hidden-reference.json") for key, root in archives.items()}
    rows = []
    for family, info in catalog.items():
        old = original[family]
        agreement = consensus([item["vector"] for item in old["candidates"]], 64)
        traces = rule_trace(old, domain)
        for name, expected in references[info["cohort"]][info["family"]]["rows"].items():
            index = int(name)
            if agreement[index] is None or (agreement[index] == "1") == expected:
                continue
            rows.append(
                {
                    "family": family,
                    "profile": index,
                    "expected": expected,
                    "active_anchors": traces[index],
                    "contributing_source": {
                        anchor: old["source_inventory"][anchor]["text"]
                        for items in traces[index].values()
                        for anchor in items
                    },
                }
            )
    return {"errors": rows, "by_family": dict(Counter(item["family"] for item in rows))}


def expand(recovered_root, output):
    parent, base = recovery.recovered(recovered_root)
    _, catalog, _ = portfolio.archive(parent)
    domain = cedar_domain()
    completed, expanded, audit = {}, {}, {}
    for key, info in catalog.items():
        source = info["source"]
        completed[key], completion = complete_literal_requirements(source, base[key], domain)
        expanded[key], audit[key] = expand_family(source, completed[key], domain)
        audit[key]["deterministic_completion"] = completion
    output.mkdir(mode=0o700)
    write(output / "completed.json", completed)
    write(output / "candidates.json", expanded)
    write(output / "audit.json", audit)
    write(
        output / "lock.json",
        {
            "protocol": "policyproof-r83-source-variants-v1",
            "code_sha256": file_hash(Path(__file__)),
            "recovery_sha256": file_hash(recovered_root / "candidate-lock.json"),
            "completed_sha256": file_hash(output / "completed.json"),
            "candidates_sha256": file_hash(output / "candidates.json"),
            "audit_sha256": file_hash(output / "audit.json"),
        },
    )


def evaluate(recovered_root, output, score_path):
    parent, base = recovery.recovered(recovered_root)
    lock = read(output / "lock.json")
    if (
        lock["code_sha256"] != file_hash(Path(__file__))
        or lock["recovery_sha256"] != file_hash(recovered_root / "candidate-lock.json")
        or lock["completed_sha256"] != file_hash(output / "completed.json")
        or lock["candidates_sha256"] != file_hash(output / "candidates.json")
        or lock["audit_sha256"] != file_hash(output / "audit.json")
    ):
        raise ValueError("source alternatives or compiler changed after the lock")
    expanded = read(output / "candidates.json")
    completed = read(output / "completed.json")
    selected = portfolio.policies(
        parent,
        {
            "recovered": base,
            "source_completed": completed,
            "expanded": expanded,
        },
    )
    result = portfolio.score(parent, selected)
    archives, catalog, original = portfolio.archive(parent, deep=True)
    result["r82_unanimous_error_trace"] = diagnose_unanimous(
        archives, catalog, original, cedar_domain()
    )
    write(score_path, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "score"))
    parser.add_argument("recovery", type=Path)
    parser.add_argument("expansion", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        expand(args.recovery, args.expansion)
    else:
        if args.output is None:
            parser.error("score requires --output")
        evaluate(args.recovery, args.expansion, args.output)


if __name__ == "__main__":
    main()
