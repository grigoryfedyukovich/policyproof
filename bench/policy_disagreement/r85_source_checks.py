"""Check narrow, source-derived rule roles and necessary Cedar grant qualifiers."""

from __future__ import annotations

import re

from app.dsl.ast import Expr

from . import r85_composed as contract
from . import r85_context_replay as context
from .authoring import parse_json, recover_json
from .r8_clauses import Match, matcher, sentences
from .study import digest, stable
from .witness import cedar_domain

REQUIREMENT = re.compile(
    r"^(?:(?:reading|editing|read requests?|edit requests?) (?:also |additionally )?requires?\b"
    r"|(?:(?:on|for) (?:an? |the )?(?:unrestricted|restricted) "
    r"(?:documents?|items?|records?|files?)[, ]+)?"
    r"the (?:read|edit) grant(?: for (?:an? |the )?(?:unrestricted|restricted) "
    r"(?:documents?|items?|records?|files?))? (?:also |additionally )?requires?\b)",
    re.IGNORECASE,
)
QUALIFIED_GRANT = re.compile(
    r"(?:an? |the )(?:(?P<activity>active|unsuspended|suspended) )?"
    r"(?P<actor>member|nonmember|owner|nonowner) may "
    r"(?P<action>read or edit|edit or read|read|edit) "
    r"(?:an? |the )(?:(?P<resource>restricted|unrestricted) )?"
    r"(?:documents?|items?|records?|files?)"
    r"(?: (?P<approval>after|with|without)(?: temporary)? approval)?\.",
    re.IGNORECASE,
)


def constraints(source):
    """Recognize only explicit conditions in a closed set of sentence forms."""
    result = {}
    for key, row in sentences(source).items():
        if REQUIREMENT.match(row.text):
            result[key] = {"role": "requirement"}
            continue
        match = QUALIFIED_GRANT.fullmatch(row.text)
        if not match:
            continue
        terms = {key: value.lower() for key, value in match.groupdict().items() if value}
        actor = terms["actor"]
        fields = {actor.removeprefix("non"): not actor.startswith("non")}
        if "activity" in terms:
            fields["suspended"] = terms["activity"] == "suspended"
        if "resource" in terms:
            fields["restricted"] = terms["resource"] == "restricted"
        if "approval" in terms:
            fields["approved"] = terms["approval"] != "without"
        action = terms["action"] if " or " not in terms["action"] else "any"
        result[key] = {"role": "grant", "necessary": {"action": action, "groups": [fields]}}
    return result


def packet(source, author):
    issued = contract.packet(source, author)
    issued["source_constraints"] = constraints(source)
    issued["instructions"] += (
        " The source_constraints field identifies explicit roles and necessary terms for some "
        "sentences. A requirement restricts an existing grant. For example, 'Editing requires "
        "approval' supplies an edit barrier cleared by approval, not an independent edit grant. "
        "For a source grant with necessary terms, keep its conjunctive terms together in one "
        "match group and use action any when both read and edit are explicitly granted. "
        "Do not split those terms into alternative groups. Conditions already enforced by "
        "an independent applicable restriction may be factored out of the grant. "
        "Legal alternative conditions belong in separate groups. If a condition applies to "
        "several actions, represent its scope explicitly."
    )
    return issued


def role_findings(meanings, obligations):
    return [
        {"code": "requirement_as_grant", "sentence": key}
        for key, requirement in obligations.items()
        if requirement["role"] == "requirement"
        and isinstance(item := meanings.get(key), contract.Rules)
        and item.grants
    ]


def conjunction_findings(meanings, obligations, expression):
    domain = cedar_domain()
    allowed = domain.table(Expr.model_validate(expression))
    result = []
    for key, rule in obligations.items():
        item = meanings.get(key)
        if rule["role"] != "grant" or not isinstance(item, contract.Rules) or not item.grants:
            continue
        required = domain.table(matcher(Match.model_validate(rule["necessary"])))
        for index, grant in enumerate(item.grants):
            actual = domain.table(matcher(grant))
            for row, (grant_applies, policy_allows, necessary) in enumerate(
                zip(actual, allowed, required, strict=True)
            ):
                if grant_applies and policy_allows and not necessary:
                    result.append(
                        {
                            "code": "grant_bypasses_necessary_terms",
                            "sentence": key,
                            "grant_index": index,
                            "necessary": rule["necessary"],
                            "profile_index": row,
                            "facts": domain.rows[row],
                        }
                    )
                    break
    return result


def admit(raw, issued):
    """Preserve the original authoring reply; report usable and flagged paths separately."""
    reply = contract.Reply.model_validate(parse_json(recover_json(raw)[0]))
    binding = (issued["author"], digest(stable(issued)))
    if (reply.author, reply.packet_sha256) != binding:
        raise ValueError("submission does not bind to the issued packet and author")
    source = issued["source"]
    obligations = constraints(source)
    if "source_constraints" in issued and issued["source_constraints"] != obligations:
        raise ValueError("packet source constraints differ from the host analysis")
    findings = role_findings(reply.meanings, obligations) if reply.status == "translated" else []
    try:
        candidate = context.admit(raw, issued)
    except ValueError as error:
        candidate = {"status": "invalid", "error": str(error)}
    if candidate["status"] == "accepted":
        findings.extend(conjunction_findings(reply.meanings, obligations, candidate["formula"]))
    inventory = sentences(source)
    for finding in findings:
        item = inventory[finding["sentence"]]
        finding.update(text=item.text, span=item.span.model_dump(mode="json"))
    if findings:
        return {"status": "flagged", "findings": findings, "unchecked": candidate}
    return candidate | {"findings": []}
