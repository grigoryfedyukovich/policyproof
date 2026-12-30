"""Compare a complete source interpretation with a submitted Cedar decision."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace

from app.dsl.ast import Expr

from . import r88_reader_contract as reader
from . import r89_global_prohibition_guard as cli
from . import r89_global_prohibition_guard_v2 as prior
from . import r89_scoped_source_guard as grant_parser
from . import r89_scoped_source_guard_v2 as scope
from .witness import cedar_domain

PROTOCOL = "policyproof-r89-denial-scope-guard-v1"
ROLE = r"member|owner"
CATEGORY = r"restricted|unrestricted"
DOCUMENT = rf"(?:(?:an?|the) )?(?P<category>{CATEGORY}) documents?"
ACCESS = (
    r"(?P<action>(?:both )?(?:reading and editing|editing and reading)|"
    r"reading or editing|editing or reading|reading|editing)"
)
GLOBAL_PREFIX = re.compile(r"^(?:under|for|across) (?:all|every) grants?, ")
GLOBAL_SUFFIX = re.compile(r" under (?:all|every) grants?$")
GLOBAL_DENIAL = re.compile(
    r"(?P<subject>(?:a|the) suspended requester"
    r"(?: who does not own (?:a|the) document)?|suspended (?:document )?owners) "
    rf"(?:is|are) denied (?:{ACCESS} (?:{DOCUMENT}|either category of documents?)|"
    r"all requests(?:, covering both document categories and both reading and editing)?)"
    r"(?P<exception> when the request lacks approval| unless the request has approval)?"
)
GLOBAL_WAIVER = re.compile(
    r"(?:temporary )?approval (?:lifts|clears|waives) the global suspension prohibition on "
    rf"(?P<action>reading|editing) {DOCUMENT}"
    r"(?: while leaving every grant's prerequisites in force)?"
)
LOCAL_DENIAL = re.compile(
    r"when (?:(?:a|the) requester is suspended|"
    r"(?P<exception>(?:a|the) suspended requester's request lacks approval)), "
    rf"(?:permission under the|the) (?P<role>{ROLE}) grant to (?P<action>read|edit) {DOCUMENT} "
    r"is blocked"
    rf"(?:, while the independent (?P<independent>{ROLE}) grant"
    rf"(?: to (?P<other_action>read|edit) (?P<other_category>{CATEGORY}) documents?)?"
    r" is outside this denial)?"
)
LOCAL_CATEGORY_DENIAL = re.compile(
    rf"(?:a|the) suspended requester cannot use the (?P<role>{ROLE}) "
    rf"(?P<action>reading|editing) grant for {DOCUMENT}, "
    rf"though that grant also covers (?P<other_category>{CATEGORY}) documents? "
    rf"and the independent (?P<independent>{ROLE}) "
    r"(?P<other_action>reading|editing) grant is outside this denial"
)


@dataclass(frozen=True)
class Waiver:
    sentence: str
    terms: dict[str, bool]


@dataclass(frozen=True)
class Denial:
    sentence: str
    terms: dict[str, bool]
    grant_sentence: str | None = None
    waivers: tuple[Waiver, ...] = ()


def action_terms(action):
    if action in ("editing", "edit"):
        return {"edit": True}
    if action in ("reading", "read"):
        return {"edit": False}
    return {}


def format_clause(text):
    return " ".join(text.casefold().replace("’", "'").split()).removesuffix(".")


def global_denial(sentence, text):
    if terms := scope.global_prohibition(text) or prior.conditional_prohibition(text):
        return Denial(sentence, terms)
    normalized = format_clause(text)
    clause = GLOBAL_SUFFIX.sub("", GLOBAL_PREFIX.sub("", normalized))
    if clause == normalized or (match := GLOBAL_DENIAL.fullmatch(clause)) is None:
        return None
    terms = {"suspended": True} | action_terms(match["action"])
    if match["category"]:
        terms["restricted"] = match["category"] == "restricted"
    subject = match["subject"]
    if subject.endswith("owners"):
        terms["owner"] = True
    elif "does not own" in subject:
        terms["owner"] = False
    waivers = (Waiver(sentence, {"approved": True}),) if match["exception"] else ()
    return Denial(sentence, terms, waivers=waivers)


def matching_grants(grants, role, edit, restricted):
    return [
        sentence
        for sentence, grant in grants.items()
        if grant.terms.get(role) is True
        and ("edit" if edit else "read") in grant.actions
        and grant.terms.get("restricted", restricted) == restricted
    ]


def local_denial(sentence, clause, grants):
    match = LOCAL_DENIAL.fullmatch(clause)
    both_categories = match is None
    if match is None and (match := LOCAL_CATEGORY_DENIAL.fullmatch(clause)) is None:
        return None
    edit = action_terms(match["action"])["edit"]
    restricted = match["category"] == "restricted"
    targets = matching_grants(grants, match["role"], edit, restricted)
    if len(targets) != 1:
        return None
    (target,) = targets
    if both_categories and (
        "restricted" in grants[target].terms or match["other_category"] == match["category"]
    ):
        return None
    if independent := match["independent"]:
        independent_action = match["other_action"] or match["action"]
        independent_grants = matching_grants(
            grants, independent, action_terms(independent_action)["edit"], restricted
        )
        if independent == match["role"] or len(set(independent_grants) - {target}) != 1:
            return None
        if not both_categories and match["other_category"] not in (None, match["category"]):
            return None
    waiver = (Waiver(sentence, {"approved": True}),) if match.groupdict().get("exception") else ()
    return Denial(
        sentence, {"suspended": True, "edit": edit, "restricted": restricted}, target, waiver
    )


def bind_waiver(waiver, denials):
    action_and_category = {
        field: value for field, value in waiver.terms.items() if field != "approved"
    }
    matches = [
        i
        for i, denial in enumerate(denials)
        if denial.grant_sentence is None
        and denial.terms.get("suspended") is True
        and all(
            denial.terms.get(field, value) == value for field, value in action_and_category.items()
        )
    ]
    if len(matches) != 1:
        return False
    (i,) = matches
    denial = denials[i]
    if denial.terms.keys() - {"suspended", "edit", "restricted"}:
        return False
    denials[i] = replace(denial, waivers=(*denial.waivers, waiver))
    return True


def source_rules(inventory):
    """Resolve grant and waiver scope independently of the submitted reading."""
    notes = set(reader.host_notes(inventory))
    grants = {}
    for sentence, span in inventory.items():
        text = span["text"]
        if grant := grant_parser.parse_grant(text) or scope.either_category_grant(text):
            grants[sentence] = grant
    denials, waivers, unresolved = [], [], []
    for sentence, span in inventory.items():
        if sentence in grants or sentence in notes:
            continue
        text = span["text"]
        clause = format_clause(text)
        if denial := global_denial(sentence, text) or local_denial(sentence, clause, grants):
            denials.append(denial)
        elif match := GLOBAL_WAIVER.fullmatch(clause):
            terms = {"approved": True, "restricted": match["category"] == "restricted"}
            waivers.append(Waiver(sentence, terms | action_terms(match["action"])))
        else:
            unresolved.append(sentence)
    unresolved.extend(waiver.sentence for waiver in waivers if not bind_waiver(waiver, denials))
    return grants, denials, sorted(unresolved)


def matches(facts, terms):
    return all(facts[field] == value for field, value in terms.items())


def source_decision(facts, grants, denials):
    action = "edit" if facts["edit"] else "read"
    eligible = [
        sentence
        for sentence, grant in grants.items()
        if action in grant.actions and matches(facts, grant.terms)
    ]
    blocking = []
    applied_waivers = []
    blocked_grants = set()
    for denial in denials:
        relevant = (
            eligible
            if denial.grant_sentence is None
            else [grant for grant in eligible if grant == denial.grant_sentence]
        )
        if not relevant or not matches(facts, denial.terms):
            continue
        lifted = [waiver.sentence for waiver in denial.waivers if matches(facts, waiver.terms)]
        if lifted:
            applied_waivers.extend(lifted)
        else:
            blocking.append(denial.sentence)
            blocked_grants.update(relevant)
    surviving = [grant for grant in eligible if grant not in blocked_grants]
    return {
        "allowed": bool(surviving),
        "eligible_grants": eligible,
        "surviving_grants": surviving,
        "blocking_denials": blocking,
        "applicable_waivers": sorted(set(applied_waivers)),
    }


def inspect(formula, inventory):
    grants, denials, unresolved = source_rules(inventory)
    report = {
        "protocol": PROTOCOL,
        "grant_sentences": sorted(grants),
        "denials": [asdict(denial) for denial in denials],
        "unresolved_sentences": unresolved,
        "findings": [],
    }
    if unresolved or not grants or not denials:
        return report | {"status": "incomplete_source" if unresolved else "no_comparison"}
    domain = cedar_domain()
    candidate = domain.table(Expr.model_validate(formula))
    reviewed = [source_decision(facts, grants, denials) for facts in domain.rows]
    for permits, code in (
        (True, "source_policy_false_permission"),
        (False, "source_policy_false_denial"),
    ):
        indices = [
            i
            for i, (actual, expected) in enumerate(zip(candidate, reviewed, strict=True))
            if actual == permits and actual != expected["allowed"]
        ]
        if indices:
            i = indices[0]
            report["findings"].append(
                {
                    "code": code,
                    "profile_indices": indices,
                    "witness": domain.rows[i],
                    "source_decision": reviewed[i],
                }
            )
    return report | {"status": "disagreement" if report["findings"] else "equivalent"}


def admit(raw, packet):
    base = prior.admit(raw, packet)
    candidate = base if base["status"] == "accepted" else base.get("unchecked", {})
    if "formula" not in candidate:
        return base | {"denial_scope_guard": {"protocol": PROTOCOL, "status": "no_candidate"}}
    report = inspect(candidate["formula"], base["source_spans"])
    result = base | {"denial_scope_guard": report}
    if not report["findings"]:
        return result
    if base["status"] == "accepted":
        result["unchecked"] = {"status": "accepted", "formula": result.pop("formula")}
    return result | {"status": "flagged", "findings": [*base["findings"], *report["findings"]]}


if __name__ == "__main__":
    cli.main(admit)
