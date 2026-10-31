"""Handling of questions that match no policy outcome."""

from __future__ import annotations

import re
from typing import Any

from . import phase2_atoms, question_match, vocab_ontology

_UNMATCHED_QUESTION_WEAK_EVIDENCE_TOKENS = frozenset({
    # Very common policy actions / nouns.  Sharing only these establishes a
    # topic, not the proposition the question asks about.
    "pay", "paid", "payed", "tax", "duty", "duties", "need", "needs", "needed",
    "right", "rights", "account", "company", "contract", "support", "course",
    "land", "registration", "eligible", "eligibility", "make", "use", "give",
    "take", "choose", "allow", "allowed", "required", "require", "rule", "rules",
    "information", "decision", "decisions", "work", "claim", "request",
})


def _unmatched_question_stem(token: str) -> str:
    """Cheap morphology normalisation used only for refinement routing.

    This is deliberately not used for policy identity or verification.  Its job is
    merely to recognise pairs such as ``planned/planning`` or ``agreed/agree``
    when deciding whether another question-translation call has positive evidence.
    """
    word = (token or "").lower()
    if len(word) > 5 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 4 and word.endswith("ed"):
        return word[:-2]
    if len(word) > 4 and word.endswith("es"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s"):
        return word[:-1]
    return word


def _stem_routing_tokens(tokens: Any) -> set[str]:
    return {_unmatched_question_stem(str(token)) for token in (tokens or ()) if str(token)}


def _unmatched_question_predicate_tokens(question_text: str) -> set[str]:
    """Return light-weight predicate cues from common question constructions.

    No semantic decision depends on this helper.  It only prevents a retry from
    being justified by topic nouns alone.  We inspect verbs following ``to`` and a
    small window after modal auxiliaries, plus predicates after a copula.  Keeping
    a couple of candidates is preferable to pretending this is a full parser.
    """
    words = [_unmatched_question_stem(w) for w in re.findall(r"[a-z0-9]+", (question_text or "").lower())]
    if not words:
        return set()
    predicates: set[str] = set()
    skip = {
        "i", "we", "you", "he", "she", "they", "it", "my", "our", "your",
        "his", "her", "their", "the", "a", "an", "this", "that", "not", "still",
        "be", "do", "does", "did",
    }
    subject_words = _stem_routing_tokens(
        token for marker in vocab_ontology._DISTINCT_SUBJECT_MARKERS
        for token in re.findall(r"[a-z0-9]+", marker.lower())
    ) | {"sister", "brother", "sibling", "mother", "father"}

    # Infinitives are the cleanest cue: "need to pay", "choose not to negotiate".
    for i, word in enumerate(words[:-1]):
        if word != "to":
            continue
        j = i + 1
        while j < len(words) and words[j] in skip:
            j += 1
        if j < len(words):
            predicates.add(words[j])

    # Modal questions: keep one nearby predicate cue.  Skip known role markers
    # ("can the employer choose ...") but do not walk farther into the object
    # phrase: doing so made "British" look like the predicate of "can I have my
    # British passport back?" and recreated the topic-only false positive.
    modals = {"can", "could", "may", "might", "must", "should", "would", "will", "shall"}
    for i, word in enumerate(words):
        if word not in modals:
            continue
        for candidate in words[i + 1:i + 7]:
            if candidate in skip or candidate in {"and", "or", "but"} or candidate in subject_words:
                continue
            predicates.add(candidate)
            break

    # Passive/copular questions: "account be closed", "job was verbally agreed".
    for i, word in enumerate(words[:-1]):
        if word not in {"be", "is", "are", "was", "were"}:
            continue
        kept = 0
        for candidate in words[i + 1:i + 5]:
            if candidate in skip or candidate in subject_words or candidate in {"only", "never", "already"}:
                continue
            predicates.add(candidate)
            kept += 1
            if kept >= 2:
                break
    return predicates


def plausible_outcome_candidates_for_unmatched_question(
    question_text: str,
    outcome_candidates: Any,
    *,
    name_map: dict[str, str] | None = None,
    max_targets: int = 5,
) -> list[str]:
    """Return source-backed sinks with strong evidence for question-only retry.

    ``matched=false`` alone is not evidence that asking the same translator again
    can help.  A candidate must now share the requested predicate/action together
    with a distinctive argument/modifier, *or* cover several distinctive concepts
    from the question.  This rejects topic-only similarities such as
    ``passport``→``citizenship``, ``CBT``→``driving licence`` and
    ``close account``→``view account`` while preserving concrete alternatives such
    as ``claim Gift Aid``, ``pay ... maths and English``, ``planned leaving date``
    and ``negotiate``.

    This is routing only.  It never changes the verifier conclusion or declares a
    candidate to be correct. Query-relevant unsupported policy is handled
    separately and has higher priority because it can create a genuinely missing
    sink.
    """
    if max_targets <= 0:
        return []

    subject_tokens: set[str] = set()
    for marker in vocab_ontology._DISTINCT_SUBJECT_MARKERS:
        subject_tokens.update(re.findall(r"[a-z0-9]+", marker.lower()))
    routing_generic = (
        set(question_match._UNSUPPORTED_OVERLAP_GENERIC_TOKENS)
        | set(vocab_ontology._DISTINGUISHING_MODIFIER_TOKENS)
        | subject_tokens
        | {
            "i", "me", "my", "we", "us", "our", "he", "him",
            "she", "them", "they", "it", "its", "as",
        }
    )

    q_tokens = _stem_routing_tokens(
        set(question_match._expand_question_tokens(question_text or "")) - routing_generic
    )
    if not q_tokens:
        return []
    weak = _stem_routing_tokens(_UNMATCHED_QUESTION_WEAK_EVIDENCE_TOKENS)
    q_distinctive = {token for token in (q_tokens - weak) if not vocab_ontology._is_number_token(token)}
    predicates = _unmatched_question_predicate_tokens(question_text)

    name_map = name_map or {}
    ranked: list[tuple[float, str]] = []
    for raw_sid in outcome_candidates or ():
        sid = str(raw_sid or "")
        if not sid:
            continue
        raw_symbol_tokens = set(question_match._symbol_tokens(sid, name_map.get(sid)))
        s_all_tokens = _stem_routing_tokens(raw_symbol_tokens)
        s_tokens = _stem_routing_tokens(raw_symbol_tokens - routing_generic)
        if not s_tokens:
            continue
        overlap = q_tokens & s_tokens
        distinctive = {token for token in (q_distinctive & s_tokens) if not vocab_ontology._is_number_token(token)}
        if not overlap:
            continue

        predicate_overlap = predicates & s_all_tokens
        strong_predicate_overlap = predicate_overlap - weak
        weak_predicate_overlap = predicate_overlap & weak
        distinctive_coverage = len(distinctive) / max(1, len(q_distinctive))

        # Strong paraphrase evidence: several independent concepts agree even if
        # the surface verb differs (e.g. interest + personal + income).
        strong_multi_concept = len(distinctive) >= 3

        # Two distinctive concepts can suffice only when they explain most of the
        # question's non-generic proposition (e.g. "open register").  This drops
        # broad context pairs such as "British citizenship" in a passport-return
        # question or "driving licence" in a CBT-requirement question.
        strong_coverage = len(distinctive) >= 2 and distinctive_coverage >= 0.60

        # A directly shared non-generic predicate is strong evidence.  For tiny
        # questions ("choose not to negotiate") the predicate itself can be the
        # only distinctive content; otherwise require a distinctive argument too.
        strong_predicate = bool(strong_predicate_overlap) and (
            len(strong_predicate_overlap) >= 2
            or bool(distinctive - strong_predicate_overlap)
            or len(q_distinctive) <= 2
        )

        # Light verbs such as pay/make/use are ubiquitous.  They count only when
        # tied to a distinctive object such as gambling, maths, customs or a
        # changed registration field.
        qualified_light_predicate = bool(weak_predicate_overlap) and bool(distinctive)

        if not (strong_multi_concept or strong_coverage or strong_predicate or qualified_light_predicate):
            continue

        score = (
            4.0 * len(strong_predicate_overlap)
            + 2.0 * len(distinctive)
            + distinctive_coverage
            + 0.25 * len(weak_predicate_overlap)
        )
        ranked.append((score, sid))

    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [sid for _score, sid in ranked[:max_targets]]


_OBLIGATION_QUESTION_RE = re.compile(
    r"\b(?:must|need\s+to|needs\s+to|have\s+to|has\s+to|required\s+to|"
    r"supposed\s+to|obliged\s+to)\b",
    re.I,
)


def _unmatched_policy_routing_tokens(text: str) -> set[str]:
    """Content tokens suitable for unmatched-policy refinement routing.

    Subject/role words and generic administrative nouns establish topic, not the
    asked predicate.  Removing them prevents e.g. ``attorney`` or ``application``
    alone from turning any nearby unsupported sentence into a policy target.
    """
    subject_tokens: set[str] = set()
    for marker in vocab_ontology._DISTINCT_SUBJECT_MARKERS:
        subject_tokens.update(re.findall(r"[a-z0-9]+", marker.lower()))
    return (
        set(question_match._expand_question_tokens(text or ""))
        - set(question_match._UNSUPPORTED_OVERLAP_GENERIC_TOKENS)
        - set(vocab_ontology._DISTINGUISHING_MODIFIER_TOKENS)
        - subject_tokens
        - {
            "i", "me", "my", "we", "us", "our", "you", "your",
            "he", "him", "his", "she", "her", "they", "them", "their",
            "it", "its", "also", "still", "anything", "something",
        }
    )


def unsupported_fragments_relevant_to_unmatched_question(
    fragments: Any,
    question_text: str,
    *,
    max_targets: int = 3,
) -> list[str]:
    """Return unsupported policy units with positive missing-sink evidence.

    For an unmatched question there is no resolved sink to anchor relevance, so
    ordinary lexical overlap is too weak: role/topic words can make almost any
    nearby source unit look relevant.  Refinement is worthwhile only when the
    retained source itself looks policy-bearing *and* shares at least two
    predicate-level concepts with the question.  Non-deontic questions use the
    same two-concept floor but do not require a modal/policy cue.

    This is deliberately conservative routing.  It never changes the verdict;
    when evidence is insufficient we terminate the unmatched first pass rather
    than asking a stronger policy translator to guess a missing sink.
    """
    if max_targets <= 0:
        return []
    q_tokens = _unmatched_policy_routing_tokens(question_text or "")
    if not q_tokens:
        return []

    deontic_question = bool(
        phase2_atoms._question_is_permission(question_text)
        or _OBLIGATION_QUESTION_RE.search(question_text or "")
        or re.search(r"\b(?:eligible|eligibility|entitled|right\s+to)\b", question_text or "", re.I)
    )

    ranked: list[tuple[float, int, str]] = []
    for fragment in fragments or ():
        text_value = (
            fragment.get("text", "") if isinstance(fragment, dict)
            else getattr(fragment, "text", "")
        )
        text_value = str(text_value or "").strip()
        if not text_value:
            continue
        if deontic_question and not question_match._HARD_POLICY_CUE_RE.search(text_value):
            continue

        f_tokens = _unmatched_policy_routing_tokens(text_value)
        distinctive = q_tokens & f_tokens
        if len(distinctive) < 2:
            continue

        coverage = len(distinctive) / max(1, len(q_tokens))
        # Two exact predicate concepts are the minimum.  More overlap is ranked
        # higher, but topic-only role/admin words have already been removed.
        score = float(len(distinctive)) + coverage
        ranked.append((score, len(text_value), text_value))

    if not ranked:
        return []
    ranked.sort(key=lambda item: (-item[0], item[1], item[2]))
    best = ranked[0][0]
    selected = [text for score, _length, text in ranked if score >= best - 0.5]
    return list(dict.fromkeys(selected))[:max_targets]
