"""Conservative source-local classification of lexical policy overlaps.

This recognizes closed communication/document-content constructions that mention
a different queried act. It is not a general materiality classifier.
No CAR reason, model judgment, solver finding or gold answer is an input.
"""

from __future__ import annotations

import hashlib
import re
from enum import StrEnum
from typing import Any

VERSION = "source-act-scope-v1"


class ScopeClass(StrEnum):
    UNRESOLVED = "unresolved"
    POSSIBLE_RESTRICTION = "possible_restriction"
    MESSAGE_PAYLOAD = "separate_communication_payload"
    DOCUMENT_CONTENTS = "separate_document_contents"
    POST_EVENT = "communication_after_queried_event"

# Any unresolved norm, condition, status change or cross-action prerequisite
# prevents a release. In particular, future tense alone is never sufficient.
_RISK = re.compile(
    r"\b(?:must|shall|may|can|cannot|could|should|would|not|never|only|"
    r"required?|requirements?|needs?|unless|except(?:ions?)?|if|when|whenever|"
    r"before|until|once|without|provided|providing|subject|conditional|conditions?|"
    r"prerequisites?|restrictions?|eligible|eligibility|ineligible|entitled|"
    r"allowed|permitted|prohibited|forbidden|barred|banned|denied|refused|rejected|"
    r"deadline|right|rights|approval|consent|"
    r"permission|authori[sz](?:ation|ed)|valid(?:ity)?|invalid|expires?|expiry|"
    r"ceases?|lapses?|terminat\w*|withdraw\w*|revok\w*|depend\w*|"
    r"binding|obligation|duties|penalt\w*)\b|\b(?:have|has)\s+to\b",
    re.I,
)
_INHERITED_RISK = re.compile(
    r"\b(?:must|shall|required?|requirements?|only|unless|except(?:ions?)?|"
    r"if|before|until|provided|subject|conditions?|prerequisites?|restrictions?|"
    r"eligibility|approval|consent|permission|obligation|duties)\b|"
    r"^(?:do\s+the\s+following|follow\s+these|to\s+.+[:,])", re.I,
)
_COMMUNICATE = {"write", "send", "provide", "publish", "issue", "notify", "inform"}
_COMMUNICATION_TARGETS = _COMMUNICATE | {
    "receive", "read", "get", "obtain", "learn", "hear", "access", "deliver",
}
_CLAUSE = re.compile(
    r"^(?:(?:afterwards|subsequently|then)\s+)?"
    r"(?P<actor>(?:the|your|our)\s+[a-z][a-z'’\-]*(?:\s+[a-z][a-z'’\-]*){0,4})"
    r"\s+(?P<modal>will|should)\s+(?P<act>write|send|provide|publish|issue|notify|inform)\b"
    r"(?P<rest>.+)$", re.I,
)
_POST_EVENT = re.compile(
    r"^After\s+(?P<event>.+?)\s+"
    r"(?P<actor>(?:the|your|our)\s+[a-z][a-z'’\-]*(?:\s+[a-z][a-z'’\-]*){0,4})"
    r"\s+(?P<modal>will|should)\s+(?P<act>write|send|provide|publish|issue|notify|inform)\b"
    r"(?P<rest>.+)$", re.I,
)
_DOCUMENT = re.compile(
    r"^(?P<actor>(?:the|your|our)\s+[a-z][a-z'’\-]*(?:\s+[a-z][a-z'’\-]*){0,4})"
    r"\s+should\s+(?:put|keep|provide|maintain|publish)\b.+?"
    r"\b(?:procedure|guide|manual|handbook|document|notice|policy|instructions)\b", re.I,
)
_PAYLOAD = re.compile(
    r"\b(?:setting\s+out|information\s+(?:about|on)|details\s+(?:about|of)|"
    r"instructions\s+(?:about|on|for))\b", re.I,
)


def _closed_target_mention(content: str, targets: dict[str, set[str]], *, event: bool) -> bool:
    """Accept only a nominal event or a simple 'how to ACT OBJECT' mention.

    An arbitrary tail such as 'which closes tomorrow' is not message-content
    evidence merely because the sentence began with a communication verb.
    Object vocabulary comes from the declared target, not a policy noun list.
    """
    function_words = {"the", "a", "an", "my", "your", "our", "their", "its", "of", "for", "to"}
    for sid, actions in targets.items():
        vocabulary = set(re.findall(r"[a-z]+", sid.lower())) | actions | function_words
        if event:
            vocabulary |= {"meeting", "hearing", "session", "process", "decision"}
            words = set(re.findall(r"[a-z]+", content.lower()))
            if not words <= vocabulary:
                return False
            continue
        found = False
        for match in re.finditer(r"\bhow\s+to\s+([a-z]+)\b([^.!?\n]*)", content, re.I):
            if match[1].lower() not in actions:
                continue
            # Possessive determiners modify the object; they are not an extra
            # predicate. All remaining object words must be declared.
            tail = re.sub(r"\b[a-z]+['’]s\b", "", match[2], flags=re.I)
            if not set(re.findall(r"[a-z]+", tail.lower())) <= vocabulary:
                return False
            found = True
        if not found:
            return False
    return True


def classify_policy_overlap(
    matches: list[str], *, policy_text: str,
    target_actions: dict[str, set[str]],
) -> dict[str, Any]:
    """Keep uncertain overlaps blocking; classify separate communication acts.

    Quotes must bind uniquely, verbatim, to complete physical source lines.
    The actor and primary act must be explicit; every target must be deontic,
    outside the communication family, and occur only in the message payload,
    interrogative document contents, or explicit preceding event.
    No actor inequality or positional distance is treated as a certificate.
    """
    source = str(policy_text or "")
    rows = []
    for text in matches:
        row: dict[str, Any] = {
            "fragment_text": text, "classification": ScopeClass.UNRESOLVED,
            "blocking": True, "reason": "source_binding_unverified",
            "source_offsets": None, "actor": None, "primary_act": None,
        }
        rows.append(row)
        if not source or not text.strip():
            continue
        occurrences = [m.start() for m in re.finditer(re.escape(text), source)]
        if len(occurrences) != 1:
            continue
        start, end = occurrences[0], occurrences[0] + len(text)
        row["source_offsets"] = {"start": start, "end": end}
        prefix = source[:start].rsplit("\n", 1)[-1]
        suffix = source[end:].split("\n", 1)[0]
        if prefix.strip() or suffix.strip():
            row["reason"] = "incomplete_source_line"
            continue
        # Preserve all preceding possible heading/intro scopes, rather than
        # assuming a fixed-radius window is sufficient. Ambiguous open scope
        # can over-block, but cannot establish a release.
        context = []
        for line in source[:start].splitlines():
            line = line.strip()
            heading_shape = bool(line and (line[0].isupper() or re.match(
                r"^(?:only|unless|except|before|until|provided|conditions|requirements|"
                r"restrictions|if|to|do\s+the\s+following|follow\s+these)\b", line, re.I)))
            if (line and (line.endswith(":") or (heading_shape and not re.search(r"[.!?]$", line)))
                    and _INHERITED_RISK.search(line)):
                context.append(line)
        previous = source[:start].rstrip().rsplit("\n", 1)[-1]
        if previous and not re.search(r"[.!?]$", previous):
            context.append(previous)
        following = source[end:].lstrip("\r\n").split("\n", 1)[0].strip()
        if following:
            context.append(following)
        row["source_context"] = context
        flat = " ".join(text.split())
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        classification = ScopeClass.MESSAGE_PAYLOAD
        risk_text = text
        outer = content = ""
        # A pronoun is not an actor certificate. Bind it to an explicit, exact
        # preceding source statement about an advisory document, then inspect
        # the complete interrogative contents list, not the CAR reason.
        if lines[0].lower() == "it should include information about:":
            referent = _DOCUMENT.match(previous)
            if referent is None or source.count(previous) != 1 or len(lines) < 2:
                row["reason"] = "document_referent_unresolved"
                continue
            if any(
                not re.match(r"^(?:how|who|what|when|where)\b", line, re.I)
                and not (re.match(r"^(?:a|an|the)\b", line, re.I) and not any(
                    set(re.findall(r"[a-z]+", line.lower())) & actions
                    for actions in target_actions.values()))
                for line in lines[1:]
            ):
                row["reason"] = "document_contents_unresolved"
                continue
            reference_start = source.rfind(previous, 0, start)
            row["referent_evidence"] = {"start": reference_start,
                "end": reference_start + len(previous), "quote": previous}
            row.update(actor=referent["actor"], primary_act="include")
            outer, content = previous, "\n".join(lines[1:])
            checked_lines = []
            for line in lines[1:]:
                # A conditional recipient question is not a condition on a
                # different action elsewhere in the contents list. A condition
                # on any queried action remains blocking.
                words = set(re.findall(r"[a-z]+", line.lower()))
                if re.match(r"^who\b", line, re.I) and not any(words & a for a in target_actions.values()):
                    line = re.sub(r"\bif\b", "", line, flags=re.I)
                if re.match(r"^how\s+(?:long|often)\b", line, re.I):
                    line = re.sub(r"\bshould\b", "", line, flags=re.I)
                checked_lines.append(line)
            risk_text = "\n".join(checked_lines) + "\n" + re.sub(r"\bshould\b", "", previous, count=1, flags=re.I)
            classification = ScopeClass.DOCUMENT_CONTENTS
            clause = None
        else:
            clause = _POST_EVENT.fullmatch(flat)
            if clause is not None:
                classification = ScopeClass.POST_EVENT
                content = clause["event"]
                outer = flat[clause.start("actor"):]
            else:
                clause = _CLAUSE.fullmatch(flat)
        if classification == ScopeClass.DOCUMENT_CONTENTS:
            pass
        elif clause is None:
            row["reason"] = "unrecognized_source_construction"
            continue
        else:
            row.update(actor=clause["actor"], primary_act=clause["act"].lower())
            if clause["modal"].lower() == "should":
                risk_text = re.sub(r"\bshould\b", "", risk_text, count=1, flags=re.I)
        if _RISK.search(risk_text) or any(_RISK.search(line) or _INHERITED_RISK.search(line)
                                          for line in context):
            row.update(classification=ScopeClass.POSSIBLE_RESTRICTION, reason="norm_condition_or_status_cue")
            continue
        if classification == ScopeClass.MESSAGE_PAYLOAD:
            payload = _PAYLOAD.search(clause["rest"])
            if payload is None:
                row["reason"] = "message_payload_unresolved"
                continue
            split = clause.start("rest") + payload.start()
            outer, content = flat[:split], flat[split:]
        if classification != ScopeClass.DOCUMENT_CONTENTS and any(
            not re.match(r"^(?:details|information|instructions)\b", line, re.I)
            for line in lines[1:]
        ):
            row["reason"] = "unresolved_list_continuation"
            continue
        if text.rstrip().endswith(":"):
            row["reason"] = "incomplete_message_list"
            continue
        outer_words = set(re.findall(r"[a-z]+", outer.lower()))
        payload_words = set(re.findall(r"[a-z]+", content.lower()))
        if not target_actions or any(
            not actions or actions & (_COMMUNICATION_TARGETS | outer_words)
            or not actions & payload_words
            for actions in target_actions.values()
        ):
            row["reason"] = "target_act_not_separate_from_communication"
            continue
        if not _closed_target_mention(content, target_actions, event=classification == ScopeClass.POST_EVENT):
            row["reason"] = "target_mention_contains_unresolved_wording"
            continue
        # An additional sentence, coordination or purpose clause could govern
        # another act rather than describe message content. Fail closed.
        if re.search(r"[.!?;]|\b(?:and|but|or|so\s+that|in\s+order\s+to)\b",
                     flat.rstrip("."), re.I):
            row["reason"] = "additional_clause_unresolved"
            continue
        row.update(classification=classification, blocking=False,
                   reason="source_bound_distinct_communication_act")
    return {
        "algorithm": VERSION,
        "policy_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "target_actions": {sid: sorted(actions) for sid, actions in sorted(target_actions.items())},
        "fragments": rows,
        "blocking_fragments": [r["fragment_text"] for r in rows if r["blocking"]],
        "nonblocking_fragments": [r["fragment_text"] for r in rows if not r["blocking"]],
    }
