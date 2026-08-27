"""
Natural-language discourse-structure preprocessor.

Splits regulatory-style English into a recursive structure tree,
emits LLM-ready atomic chunks, and keeps a reconstruction recipe
so the final FOL formula can be assembled from the LLM answers.

Promoted from bench/nl2logic_preprocessor.py: this module carries no
bench-only assumptions (no CLI state, no provider coupling, no vocab
ontology I/O) and its discourse-pattern tags (e.g. "need_before",
"only_if", "provided_that") are the direct input to the relation
classification in app.policy_builder.relation_rules — the two are
kept in this package so a change to one can't silently drift from
the other, the way it previously could across app/ and bench/.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field

_log = logging.getLogger(__name__)

# A genuine list-item boundary found by _join_soft_linebreaks() (see there)
# joins onto the surrounding text via this sentinel instead of a plain
# space or "\n". Every later stage that treats a clause as one flat string
# — _clean(), _restore(), split_sentences()'s own \s+-based regexes —
# collapses whitespace runs, which would erase a literal newline just as
# readily as the space it replaced, so a real "\n" can't carry this signal
# as far as build_list_colon() / build_must_list() need it to survive.
# U+E000 (Private Use Area — reserved by the Unicode standard for exactly
# this kind of internal application sentinel) appears in no real evidence
# text and, unlike an ASCII control character such as \x1e, is NOT matched
# by \s (Python's default Unicode-aware \s treats several ASCII control
# codes, \x1e included, as whitespace — confirmed with 'x1e'.isspace() ==
# True — which silently defeated an earlier version of this fix). It is
# consumed as a delimiter by those two functions' item-splitting regex and
# should never reach a leaf clause, but trees_to_llm_jobs() replaces any
# stray survivor with a space as a defensive fallback rather than let a
# raw sentinel character reach a prompt.
LIST_ITEM_BREAK = "\ue000"


# ---------------------------------------------------------------------------
# Normalisation helpers
# ---------------------------------------------------------------------------

_CURLY = {
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u00a0": " ", "\u00a3": "£",
}

def normalise(text: str) -> str:
    for bad, good in _CURLY.items():
        text = text.replace(bad, good)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------------------
# Sentence splitter
# ---------------------------------------------------------------------------

# Protect common abbreviations / legal tokens so the splitter does not
# treat the period inside them as a sentence boundary.
_ABBREV = re.compile(
    r"\b("
    r"Mr|Mrs|Ms|Dr|Prof|etc|e\.g|i\.e|vs|No|vol|pp|a\.m|p\.m|"
    r"form\s+C2|EP1PG|V5C|HMRC|DWP|MCA|OISC|SENCO|EHC|CASC|"
    r"COVID-19|U\.K|U\.S"
    r")\.",
    re.I,
)

_SENT_END = re.compile(
    r"(?<=[.!?])\s+(?=[A-Z\"'(])"          # classic sentence end
)

def _looks_like_complete_sentence(text: str) -> bool:
    """Starts capitalized and ends with terminal punctuation -- ordinary
    finished prose, as opposed to a bare list-item fragment (see
    _join_soft_linebreaks's in_list stickiness, which exists specifically
    because real list items routinely look nothing like this)."""
    return bool(text) and text[0].isupper() and bool(re.search(r"[.!?]$", text))


def _join_soft_linebreaks(para: str) -> str:
    """Turn single newlines that are just line-wrapping into spaces.
    Preserve breaks after ':' and before new capitalised sentences.

    A line kept separate specifically because it's a list item (not a
    soft-wrap continuation) joins onto the previous line via LIST_ITEM_BREAK
    instead of a plain space — see that constant's docstring for why a
    literal "\n" can't be used for this instead.
    """
    lines = [ln.strip() for ln in para.split("\n") if ln.strip()]
    if len(lines) <= 1:
        return para.replace("\n", " ")
    out = [lines[0]]
    # True once a colon has introduced a list/definition — sticky for the
    # rest of the paragraph (dev-13): GOV.UK eligibility bullets are
    # routinely sentence fragments with no trailing punctuation of their
    # own ("were getting Housing Benefit", "had reached State Pension
    # age") — exactly what the general soft-wrap heuristic below (no
    # trailing [.!?], next line starts lowercase) is designed to catch for
    # a genuinely wrapped single sentence. Applied to a bullet list
    # instead, it silently glues every item into one blob before
    # build_list_colon() / build_must_list() ever get a boundary to split
    # on, so only the first bullet's content survives as a distinct fact.
    # Once in list mode, only an explicit continuation connector merges a
    # line into the previous one; every other line — including a fragment
    # that happens to start lowercase — stays its own item.
    in_list = lines[0].rstrip().endswith(":")
    # sep[i] is how lines[i] (i >= 1) joins onto whatever precedes it in
    # `out`: " " for a soft-wrap merge or an ordinary line break, or
    # LIST_ITEM_BREAK for a genuine list-item boundary found while in_list.
    seps: list[str] = []
    for line in lines[1:]:
        prev = out[-1].rstrip()
        # never join across a colon that introduces a list / definition
        if prev.endswith(":"):
            out.append(line)
            seps.append(" ")
            in_list = True
            continue
        # Two consecutive complete, properly-punctuated sentences (dev-0)
        # mean we've left the bulleted list and are back in ordinary
        # prose: a real list's own items are typically bare fragments
        # (that's exactly what the stickiness above protects), so seeing
        # this pattern this far past the list's own colon means the
        # in_list state has gone stale. A DIFFERENT, unrelated colon-list
        # appearing later in the same paragraph (no blank line between
        # them) must be free to re-trigger in_list fresh via the check
        # above, not inherit a leaked True from the first list.
        if in_list and _looks_like_complete_sentence(prev) and _looks_like_complete_sentence(line):
            in_list = False
        if in_list:
            continues = line.lower().startswith(("and ", "or ", "but "))
        else:
            # soft wrap only when previous line does NOT look finished
            continues = (
                not re.search(r"[.!?]$", prev)
                and (line[0].islower()
                     or line.lower().startswith(
                         ("and ", "or ", "but ", "if ", "when ", "which ",
                          "that ", "to ", "for ", "with ", "from ", "by ",
                          "the ", "a ", "an ", "your ", "their ")))
            )
        if continues:
            out[-1] = prev + " " + line
        else:
            out.append(line)
            seps.append(LIST_ITEM_BREAK if in_list else " ")
    return out[0] + "".join(sep + ln for sep, ln in zip(seps, out[1:]))



def split_sentences(text: str) -> list[str]:
    text = normalise(text)

    # 1. paragraph split (blank lines)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]

    sentences: list[str] = []
    placeholders: dict = {}

    def _protect(m):
        key = f"__PH{len(placeholders)}__"
        placeholders[key] = m.group(0)
        return key

    for para in paragraphs:
        # join soft wraps inside the paragraph
        para = _join_soft_linebreaks(para)

        # protect abbreviations & decimals
        protected = _ABBREV.sub(_protect, para)
        protected = re.sub(r"(?<!\d)\d+\.\d+", _protect, protected)

        # Split on classic sentence ends AND on ": " that is followed by a
        # new independent sentence (capital + finite verb).
        parts = re.split(
            r"(?<=[.!?])\s+(?=[A-Z\"'(])|(?<=:)\s+(?=[A-Z][a-z]+ (?:is|are|was|were|can|may|must|will|you|the|this|disablement|payment)\b)",
            protected,
        )
        buf = ""
        for part in parts:
            part = part.strip()
            if not part:
                continue
            if buf and part[0].islower():
                buf = buf.rstrip() + " " + part
            else:
                if buf:
                    sentences.append(buf)
                buf = part
        if buf:
            sentences.append(buf)

    def _restore(s: str) -> str:
        for k, v in placeholders.items():
            s = s.replace(k, v)
        return re.sub(r"\s+", " ", s).strip()

    restored = [_restore(s) for s in sentences if len(s.strip()) > 8]
    return _split_mid_conditionals(restored)


def _split_mid_conditionals(sentences: list[str]) -> list[str]:
    """Further cut sentences that glued a new conditional onto a prior clause.

    Common in evidence-span joins, e.g.
      "... changing the child's surname If you cannot get consent, you can..."
    Also splits a trailing independent sentence after a period that the
    primary splitter missed.
    """
    out: list[str] = []
    # Split *before* a mid-string capitalised If/When/Unless that starts a
    # fresh conditional (preceded by a word char, not already sentence-initial).
    mid_if = re.compile(
        r"(?<=[a-zA-Z0-9)'\"])\s+"
        r"(?=(?:If|When|Unless|Should|Where)\b\s+(?:you|the|a|an|it|they|he|she|we)\b)",
    )
    for s in sentences:
        parts = mid_if.split(s)
        # re.split with a zero-width lookahead keeps the If… on the next part
        # but our pattern uses lookahead so the connector stays with the next
        # piece — actually the pattern is lookbehind + whitespace + lookahead,
        # so split removes the whitespace and keeps "If you…" on the right.
        for part in parts:
            part = part.strip()
            if len(part) > 8:
                out.append(part)
    return out


# ---------------------------------------------------------------------------
# Node of the analysis tree
# ---------------------------------------------------------------------------

@dataclass
class Node:
    # type encodes the discourse / logical relation at this node:
    #   implication  — if / when / before / only if / provided that / because
    #   exception    — unless / except (when|if)
    #   conjunction  — and
    #   disjunction  — or
    #   elaboration  — for example / e.g. / including (illustrative, not a new rule)
    #   list         — colon-introduced enumeration
    #   quantified   — all / every / any / no
    #   atomic       — leaf clause (no further discourse split)
    type: str
    surface: str
    children: list[Node] = field(default_factory=list)
    # Surface discourse markers that motivated this node, e.g.
    # ["if"], ["need","before"], ["unless"], ["for example"].
    connectors: list[str] = field(default_factory=list)
    # reconstruction template: format string using {0}, {1}, ... for children FOL
    recipe: str | None = None
    chunks: list[str] = field(default_factory=list)
    # meta always includes at least "pattern"; may include polarity / role hints.
    meta: dict = field(default_factory=dict)

    def is_leaf(self) -> bool:
        return self.type == "atomic" or not self.children

    def all_chunks(self) -> list[str]:
        if self.is_leaf():
            return [self.surface] if self.surface.strip() else []
        out = []
        for c in self.children:
            out.extend(c.all_chunks())
        return out

    def to_dict(self) -> dict:
        d = {
            "type": self.type,
            "surface": self.surface[:200] + ("…" if len(self.surface) > 200 else ""),
            "connectors": self.connectors,
            "recipe": self.recipe,
            "meta": self.meta,
            "children": [c.to_dict() for c in self.children],
        }
        if self.is_leaf():
            d["chunk"] = self.surface
        return d


# ---------------------------------------------------------------------------
# Pattern catalogue  (ordered from most specific to most general)
# ---------------------------------------------------------------------------

# Each entry: (name, compiled regex that captures groups, builder function)
# The builder receives (match, full_sentence, depth) and returns a Node.

def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip(" ,;:")

def build_implication(m: re.Match, surface: str, depth: int) -> Node:
    # groups: antecedent, consequent  (order may vary)
    g = m.groups()
    if len(g) >= 2 and g[0] and g[1]:
        ant, cons = _clean(g[0]), _clean(g[1])
    else:
        # fallback – treat whole thing as atomic
        return Node("atomic", surface)
    ant_node = analyse(ant, depth + 1)
    cons_node = analyse(cons, depth + 1)
    raw = m.group(0).lower()
    # "whenever" already starts with the substring "when" so it's covered
    # by the first check; "every time" / "each time" are separate synonyms
    # for the same temporal-conditional connective and need their own check.
    if raw.lstrip().startswith(("when", "every time", "each time")):
        connectors, pattern = ["when"], "when"
    elif "then" in raw:
        connectors, pattern = ["if", "then"], "if_then"
    else:
        connectors, pattern = ["if"], "if"
    return Node(
        type="implication",
        surface=surface,
        children=[ant_node, cons_node],
        connectors=connectors,
        recipe="({0}) → ({1})",
        meta={"pattern": pattern, "discourse": connectors[0]},
    )

def build_reverse_implication(m: re.Match, surface: str, depth: int) -> Node:
    """Patterns of the form 'X if Y'  (consequent first)."""
    cons, ant = _clean(m.group(1)), _clean(m.group(2))
    return Node(
        type="implication",
        surface=surface,
        children=[analyse(ant, depth + 1), analyse(cons, depth + 1)],
        connectors=["if"],
        recipe="({0}) → ({1})",
        meta={"pattern": "X if Y"},
    )

def build_unless(m: re.Match, surface: str, depth: int) -> Node:
    # "P unless Q"  ≡  ¬Q → P   or   P ∨ Q
    main, exc = _clean(m.group(1)), _clean(m.group(2))
    return Node(
        type="exception",
        surface=surface,
        children=[analyse(main, depth + 1), analyse(exc, depth + 1)],
        connectors=["unless"],
        recipe="¬({1}) → ({0})",
        meta={"pattern": "unless"},
    )

def build_because(m: re.Match, surface: str, depth: int) -> Node:
    # "P because Q"  →  Q → P
    cons, ant = _clean(m.group(1)), _clean(m.group(2))
    return Node(
        type="implication",
        surface=surface,
        children=[analyse(ant, depth + 1), analyse(cons, depth + 1)],
        connectors=["because"],
        recipe="({0}) → ({1})",
        meta={"pattern": "because"},
    )

def build_only_if(m: re.Match, surface: str, depth: int) -> Node:
    # "P only if Q"  ≡  P → Q  ≡  ¬Q → ¬P
    # Q is necessary for P.  Children are ordered [condition=Q, action=P] so
    # _role_for_child assigns role=antecedent to the condition and
    # role=consequent to the action — matching gather_expr + necessity_implies
    # (which builds ¬ant → ¬cons).
    action, condition = _clean(m.group(1)), _clean(m.group(2))
    return Node(
        type="implication",
        surface=surface,
        children=[analyse(condition, depth + 1), analyse(action, depth + 1)],
        connectors=["only if"],
        recipe="({1}) only if ({0})",
        meta={"pattern": "only if", "discourse": "only if"},
    )


def build_modal_only_if(m: re.Match, surface: str, depth: int) -> Node:
    """'You can/may/must only X if Y' — same necessity polarity as 'X only if Y'.

    Distinct from plain modal_if ('You can X if Y' → sufficiency).  The
    adverb 'only' before the verb makes the if-clause a necessary condition
    for the permission/obligation, not a sufficient one.  Without this
    pattern, modal_if's negative lookbehind only blocks the consecutive
    token pair 'only if', so 'can only … if …' was misclassified as enables
    and produced TRUE←condition false positives (dev-19).
    """
    action, condition = _clean(m.group(1)), _clean(m.group(2))
    return Node(
        type="implication",
        surface=surface,
        children=[analyse(condition, depth + 1), analyse(action, depth + 1)],
        connectors=["only if"],
        recipe="({1}) only if ({0})",
        meta={"pattern": "modal_only_if", "discourse": "only if"},
    )

def build_list_colon(m: re.Match, surface: str, depth: int) -> Node:
    """'You may be eligible for: A B C' or 'the following: …'
    Only fires when the tail looks list-like (short items, no full sentence).
    """
    # a colon flanked by digits on both sides is a time/ratio (e.g. "10:30"),
    # never a list introducer — bail out before doing anything else with it.
    if re.search(r"\d\s*$", m.group(1)) and re.match(r"^\s*\d", m.group(2)):
        return Node("atomic", surface)

    head, tail = _clean(m.group(1)), m.group(2).strip()
    # reject if tail starts a new full sentence (capital + verb-ish)
    if re.match(r"^[A-Z][a-z]+ (is|are|was|were|can|may|must|will|you|the)\b", tail):
        return Node("atomic", surface)   # let other patterns handle it

    # The tail is itself a complete "if ... " conditional sentence, not a
    # flat list of independent items -- e.g. "How much you get depends on:
    # if you have a spare room, Your Housing Benefit could be reduced if
    # you live in council housing and have a spare bedroom." Splitting on
    # "and" here (via the comma/and fallback below, or via analyse()'s own
    # top-level conjunction split once this bails) would sever the "and"
    # that belongs to the nested if-clause's own antecedent from its "if"
    # (dev-16/dev-21: this used to get caught upstream by a hardcoded
    # "how much you get depends on" head pattern that misrouted the whole
    # sentence into reverse-implication and double-wrapped it; removing
    # that surfaced this as the next failure point). Hand the tail to
    # analyse() as a single unit instead of forcing it through the list
    # splitter -- it already has its own protected "if" handling, and if
    # nothing matches it stays one atomic clause for the LLM rather than
    # getting torn apart at an arbitrary "and".
    if re.match(r"(?i)^if\b", tail):
        head_node = analyse(head, depth + 1) if head else None
        tail_node = analyse(tail, depth + 1)
        all_children = [head_node, tail_node] if head_node else [tail_node]
        return Node(
            type="list",
            surface=surface,
            children=all_children,
            connectors=[":"],
            recipe="list(" + ", ".join(f"{{{i}}}" for i in range(len(all_children))) + ")",
            meta={"pattern": "colon-list", "head": head},
        )

    # split tail on newlines / bullets / semicolons
    items = re.split(rf"{re.escape(LIST_ITEM_BREAK)}|\n+|\s*[•*]\s+|\s*;\s+", tail)
    items = [_clean(i) for i in items if _clean(i)]
    if len(items) <= 1:
        # try comma / “and” but only if items stay short
        cand = [_clean(x) for x in re.split(r",\s*(?:and\s+)?|\s+and\s+", tail) if _clean(x)]
        if cand and all(len(c) < 80 for c in cand):
            items = cand
    if not items or (len(items) == 1 and len(items[0]) > 120):
        return Node("atomic", surface)

    children = [analyse(it, depth + 1) for it in items]
    head_node = analyse(head, depth + 1) if head else None
    all_children = ([head_node] + children) if head_node else children
    return Node(
        type="list",
        surface=surface,
        children=all_children,
        connectors=[":"],
        recipe="list(" + ", ".join(f"{{{i}}}" for i in range(len(all_children))) + ")",
        meta={"pattern": "colon-list", "head": head},
    )


def build_must_list(m: re.Match, surface: str, depth: int) -> Node:
    """Eligibility / deontic obligation lists of the form:

        To be eligible, you must: A; B; C
        You must: A; B; C
        The donor must: A; B; C
        … have: A; B; C   (honours-style)

    These are the dominant GOV.UK phrasing for necessary conditions.  The
    generic colon-list path treats them as bare ``list`` nodes. Even with
    list→AND composition, a bare list never becomes a guarded implication,
    so leftover outcome refs still fall into TRUE→outcome (false positive)
    or zero sinks ("no outcome symbol").  Emit a real implication so the
    existing necessity machinery can fire.
    """
    head, tail = _clean(m.group(1)), m.group(2).strip()
    items = re.split(rf"{re.escape(LIST_ITEM_BREAK)}|\n+|\s*[•*]\s+|\s*;\s+", tail)
    items = [_clean(i) for i in items if _clean(i)]
    if len(items) <= 1:
        cand = [_clean(x) for x in re.split(r",\s*(?:and\s+)?|\s+and\s+", tail) if _clean(x)]
        if cand and all(len(c) < 100 for c in cand):
            items = cand
    if not items:
        return Node("atomic", surface)

    ant_children = [analyse(it, depth + 1) for it in items]
    if len(ant_children) == 1:
        antecedent = ant_children[0]
    else:
        antecedent = Node(
            type="conjunction",
            surface=tail,
            children=ant_children,
            connectors=["and"],
            recipe=" ∧ ".join(f"{{{i}}}" for i in range(len(ant_children))),
        )

    head_clean = re.sub(
        r"(?i)\b(?:must|have\s+to|need\s+to(?:\s+provide)?|"
        r"you(?:'ll|\s+will)?\s+need(?:\s+to(?:\s+provide)?)?|have)\s*:?\s*$",
        "",
        head,
    ).strip(" ,;")
    if not head_clean:
        head_clean = head or "eligible"
    consequent = analyse(head_clean, depth + 1)

    return Node(
        type="implication",
        surface=surface,
        children=[antecedent, consequent],
        connectors=["must"],
        recipe="({0}) → ({1})",
        meta={"pattern": "must_list", "discourse": "must", "relation_hint": "necessary"},
    )

_HAS_VERB = re.compile(
    r"\b(is|are|was|were|be|been|being|have|has|had|do|does|did|"
    r"can|could|may|might|must|shall|should|will|would|"
    r"get|gets|got|make|makes|made|take|takes|took|"
    r"need|needs|pay|pays|claim|claims|apply|applies|"
    r"live|lives|own|owns|sell|sells|die|dies|work|works|"
    r"send|sends|tell|tells|check|checks|register|registers)\b",
    re.I,
)

def _looks_like_clause(s: str) -> bool:
    """A fragment is treated as a clause only if it contains a verb-ish
    word and is reasonably long – avoids splitting coordinated NPs."""
    return bool(_HAS_VERB.search(s)) and len(s.split()) >= 4

def build_conjunction(surface: str, depth: int) -> Node | None:
    """Top-level 'and' split – only when both sides look like clauses."""
    parts = _split_top_level(surface, r"\s+and\s+|\s*,\s+and\s+")
    if len(parts) < 2:
        return None
    if sum(1 for p in parts if _looks_like_clause(p)) < 2:
        return None
    children = [analyse(p, depth + 1) for p in parts]
    return Node(
        type="conjunction",
        surface=surface,
        children=children,
        connectors=["and"],
        recipe=" ∧ ".join(f"{{{i}}}" for i in range(len(children))),
    )

def build_disjunction(surface: str, depth: int) -> Node | None:
    parts = _split_top_level(surface, r"\s+or\s+|\s*,\s+or\s+")
    if len(parts) < 2:
        return None
    if sum(1 for p in parts if _looks_like_clause(p)) < 2:
        return None
    children = [analyse(p, depth + 1) for p in parts]
    return Node(
        type="disjunction",
        surface=surface,
        children=children,
        connectors=["or"],
        recipe=" ∨ ".join(f"{{{i}}}" for i in range(len(children))),
    )

def _split_top_level(text: str, sep_re: str) -> list[str]:
    """Split on sep_re but not inside parentheses or quotes."""
    parts = []
    depth = 0
    current = []
    i = 0
    sep = re.compile(sep_re, re.I)
    while i < len(text):
        if text[i] in "([":
            depth += 1
            current.append(text[i])
            i += 1
        elif text[i] in ")]":
            depth = max(0, depth - 1)
            current.append(text[i])
            i += 1
        elif text[i] in "\"'":
            quote = text[i]
            current.append(text[i])
            i += 1
            while i < len(text) and text[i] != quote:
                current.append(text[i])
                i += 1
            if i < len(text):
                current.append(text[i])
                i += 1
        else:
            m = sep.match(text, i)
            if m and depth == 0:
                parts.append("".join(current).strip())
                current = []
                i = m.end()
            else:
                current.append(text[i])
                i += 1
    if current:
        parts.append("".join(current).strip())
    return [p for p in parts if p]


def build_if_bare(m: re.Match, surface: str, depth: int) -> Node:
    """Fallback for a leading 'if …' clause with no comma and no literal
    'then' to mark the boundary (e.g. "If you earn over £100 a week you
    must report the change."). We locate the *last* strong second-person
    modal clause ("you must/may/can/…") in the sentence and treat that as
    the consequent; everything before it is the antecedent. This is a
    heuristic — better than the previous behaviour of silently falling
    through to a flat conjunction/disjunction split, which discarded the
    conditional entirely."""
    ant, cons = _clean(m.group(1)), _clean(m.group(2))
    if not ant or not cons:
        return Node("atomic", surface)
    return Node(
        type="implication",
        surface=surface,
        children=[analyse(ant, depth + 1), analyse(cons, depth + 1)],
        connectors=["if"],
        recipe="({0}) → ({1})",
        meta={"pattern": "if_bare"},
    )


def build_modal_if_disjunctive(m: re.Match, surface: str, depth: int) -> Node:
    """'[consequent] if A, or if B[, or if C …]' → consequent ← (A ∨ B ∨ …).
    Without this, the generic reverse-implication builder only knows how to
    peel off the first 'if' and treats a repeated 'or if' as a fresh nested
    condition, mangling the disjunctive antecedent."""
    cons = _clean(m.group(1))
    ant_parts = re.split(r"(?i)\s*,?\s+or\s+if\s+", m.group(2))
    ant_parts = [_clean(p) for p in ant_parts if _clean(p)]
    if len(ant_parts) < 2:
        return Node("atomic", surface)   # shouldn't happen given the pattern, but be safe
    ant_children = [analyse(p, depth + 1) for p in ant_parts]
    antecedent = Node(
        type="disjunction",
        surface=m.group(2),
        children=ant_children,
        connectors=["or"],
        recipe=" ∨ ".join(f"{{{i}}}" for i in range(len(ant_children))),
    )
    return Node(
        type="implication",
        surface=surface,
        children=[antecedent, analyse(cons, depth + 1)],
        connectors=["if", "or"],
        recipe="({0}) → ({1})",
        meta={"pattern": "X if A-or-if-B"},
    )


def build_except(m: re.Match, surface: str, depth: int) -> Node:
    """'P except when/if Q' or 'P except Q' ≡ ¬Q → P (same shape as unless)."""
    main, exc = _clean(m.group(1)), _clean(m.group(2))
    connector = "except when" if re.search(r"(?i)except\s+when\b", m.group(0)) else (
        "except if" if re.search(r"(?i)except\s+if\b", m.group(0)) else "except"
    )
    return Node(
        type="exception",
        surface=surface,
        children=[analyse(main, depth + 1), analyse(exc, depth + 1)],
        connectors=[connector],
        recipe="¬({1}) → ({0})",
        meta={"pattern": "except", "discourse": connector},
    )


def build_provided_that(m: re.Match, surface: str, depth: int) -> Node:
    """'P provided that Q' / 'P provided Q' / 'P as long as Q' ≡ Q → P.

    The main clause is the consequent; the proviso is a necessary condition
    (same polarity as 'only if' would give P → Q, but here the surface order
    is consequent-first: P is allowed when Q holds → Q → P).
    """
    cons, ant = _clean(m.group(1)), _clean(m.group(2))
    raw = m.group(0).lower()
    if "as long as" in raw:
        connector = "as long as"
    elif "provided that" in raw:
        connector = "provided that"
    else:
        connector = "provided"
    return Node(
        type="implication",
        surface=surface,
        children=[analyse(ant, depth + 1), analyse(cons, depth + 1)],
        connectors=[connector],
        recipe="({0}) → ({1})",
        meta={"pattern": "provided_that", "discourse": connector},
    )


def build_when_reverse(m: re.Match, surface: str, depth: int) -> Node:
    """'P when/whenever/every time/each time Q' (consequent first) → Q → P.

    Distinct from leading 'When …,' etc. (build_implication handles those).
    All four phrasings are the same temporal-conditional connective reading
    ("P holds on the occasions that Q holds"), so they share one builder;
    only the recorded surface connector differs, for traceability. Without
    recognizing "every time" / "each time" / "whenever" here, a clause like
    "You can claim back 25p every time an individual donates £1" fell
    through to the atomic fallback as one unsplit clause, and the
    formalizer had no antecedent to attach — producing an unconditional
    "TRUE IMPLIES may_claim_back_25p" rule instead of the actual
    conditional (confirmed root cause of a false-positive PASS, dev-39).
    """
    cons, ant = _clean(m.group(1)), _clean(m.group(2))
    raw = m.group(0).lower()
    if "every time" in raw:
        connector = "every time"
    elif "each time" in raw:
        connector = "each time"
    elif "whenever" in raw:
        connector = "whenever"
    else:
        connector = "when"
    return Node(
        type="implication",
        surface=surface,
        children=[analyse(ant, depth + 1), analyse(cons, depth + 1)],
        connectors=[connector],
        recipe="({0}) → ({1})",
        # discourse stays the literal string "when" (not the matched
        # synonym) because relation_rules._infer_relation() and
        # trees_to_llm_jobs()'s `preferred` lookup both key off "when"/"if"
        # specifically -- see relation_rules.py:199.
        meta={"pattern": "X when Y", "discourse": "when"},
    )


def build_for_example(m: re.Match, surface: str, depth: int) -> Node:
    """'P, for example Q' / 'P (e.g. Q)' — elaboration, not a separate rule.

    Child 0 is the general claim; child 1+ are illustrative instances.
    Recipe keeps the general claim as the primary FOL; examples are
    recoverable via children for atom formalization context.
    """
    head, example = _clean(m.group(1)), _clean(m.group(2))
    # further split multiple examples on ; or ,
    parts = [_clean(x) for x in re.split(r"\s*;\s*|\s*,\s*(?:and\s+)?", example) if _clean(x)]
    if not parts:
        parts = [example]
    children = [analyse(head, depth + 1)] + [analyse(p, depth + 1) for p in parts]
    return Node(
        type="elaboration",
        surface=surface,
        children=children,
        connectors=["for example"],
        recipe="({0})",  # primary content is the head; examples are context
        meta={"pattern": "for_example", "discourse": "for example", "n_examples": len(parts)},
    )


def build_need_before(m: re.Match, surface: str, depth: int) -> Node:
    """'You need / You'll need to X before you Y' → X → Y.

    Regulatory English often states a precondition with 'need … before …'
    rather than an explicit 'if'. Treat the need-clause as antecedent and the
    action after 'before' as consequent so the tree is an implication the
    composer can turn into a rule.
    """
    ant, cons = _clean(m.group(1)), _clean(m.group(2))
    if not ant or not cons or len(ant.split()) < 2 or len(cons.split()) < 2:
        return Node("atomic", surface)
    return Node(
        type="implication",
        surface=surface,
        children=[analyse(ant, depth + 1), analyse(cons, depth + 1)],
        connectors=["need", "before"],
        recipe="({0}) → ({1})",
        # discourse is the logical connective ("before"), not the modal
        # verb ("need") — jobs and CAR compile on discourse, not connectors[0].
        meta={"pattern": "need_before", "discourse": "before"},
    )


# ---------- pattern table (order matters) ----------

# Shared subject/modal alternation used by both modal_if variants: matches
# the start of a clause like "You may …", "There must …", "The claimant is …".
_MODAL_SUBJECT = (
    r"(?:"
    r"you(?:\s+and\s+(?:your\s+)?(?:partner|spouse|husband|wife))?\s+"
    r"(?:may|might|can|could|must|will|should|do|does|don't|do not|cannot|can't|are|were|have|need)"
    r"|there\s+(?:may|might|can|could|will)"
    r"|(?:a|an|the)\s+\w[\w\s]{0,40}?\s+(?:is|are|may|can|will|must)"
    r"|your\s+\w[\w\s]{0,30}?\s+(?:is|are|may|can|will|must|could)"
    r")"
)

# "every time" / "each time" / "whenever" immediately followed by another
# condition word ("every time before the deadline", "whenever if you...")
# is not itself the real connective -- the word that follows is, and
# relation_rules.py's hedge-suppression narrowing (test_relation_rules.py,
# "emit_rule_for's hedge-suppression cue list") specifically depends on
# that exact pairing being left unsplit so it reaches that check as one
# atomic clause. Confirmed regression: without this exclusion, "You may
# claim the allowance every time before the deadline." -- an existing
# fixture for that hedge-suppression narrowing -- got wrongly split into
# implication(before the deadline. -> You may claim the allowance), which
# both misreads "before the deadline" as a genuine antecedent and skips
# the hedge check entirely by removing the single-leaf shape it requires.
_NOT_FOLLOWED_BY_ANOTHER_CONDITION_WORD = (
    r"(?!if\b|when\b|unless\b|only\b|before\b|except\b)"
)

_PATTERNS: list[tuple[str, re.Pattern, Callable]] = [
    # explicit if … then …
    ("if_then",
     re.compile(r"(?i)^if\b\s+(.+?)\s*,?\s*\bthen\b\s+(.+)$", re.S),
     build_implication),

    # leading "If …, …"  (most common in the corpus)
    ("if_comma",
     re.compile(r"(?i)^if\b\s+(.+?)\s*,\s*(.+)$", re.S),
     build_implication),

    # leading "When …, …" (temporal/conditional, same shape as if_comma)
    ("when_comma",
     re.compile(r"(?i)^when\b\s+(.+?)\s*,\s*(.+)$", re.S),
     build_implication),

    # leading "Whenever …, …" / "Every time …, …" / "Each time …, …" —
    # same temporal-conditional shape as when_comma, different connective.
    ("every_time_comma",
     re.compile(
         r"(?i)^(?:whenever|every\s+time|each\s+time)\b\s+"
         + _NOT_FOLLOWED_BY_ANOTHER_CONDITION_WORD
         + r"(.+?)\s*,\s*(.+)$",
         re.S),
     build_implication),

    # leading "If …" with NEITHER a comma NOR "then" to mark the boundary —
    # falls back to locating the last strong "you <modal>" clause as the
    # consequent. Must come after if_then/if_comma (which are more precise
    # when their markers are present) but before the pattern loop gives up
    # and lets the sentence fall through to a flat and/or split.
    ("if_bare",
     re.compile(
         r"(?i)^if\b\s+(.+)\s+(you\s+(?:must|may|might|can|could|should|will|shall|"
         r"do|does|don't|do not|cannot|can't|need|have to|has to)\b.+)$", re.S),
     build_if_bare),

    # "You'll need to X before you Y" / "You need X before Y"
    # Must come before only_if / modal_if so 'before' is not left atomic.
    ("need_before",
     re.compile(
         r"(?i)^((?:you(?:'ll| will)?\s+)?need(?:s|ed)?(?:\s+to)?\s+.+?)"
         r"\s+before\s+"
         r"((?:you\s+)?(?:make|do|can|may|might|must|apply|change|get|take|"
         r"decide|register|claim|sell|buy|leave|start|stop)\b.+)$",
         re.S,
     ),
     build_need_before),

    # Specific multi-word connectives are checked BEFORE the generic
    # "modal_if" pattern below. Previously modal_if ran first and its broad
    # "you may/can/must/are/… if …" trigger would swallow "You are eligible
    # only if X" as a plain reverse-implication, silently inverting the
    # logical polarity of "only if" (a necessary condition, P → Q) into a
    # sufficient-condition reading (Q → P). Checking only_if/unless/because
    # first — the natural "most specific first" ordering this cascade is
    # meant to follow — fixes that.

    # "… only if …"
    ("only_if",
     re.compile(r"(?i)^(.+?)\s+\bonly if\b\s+(.+)$", re.S),
     build_only_if),

    # "… unless …"
    ("unless",
     re.compile(r"(?i)^(.+?)\s+\bunless\b\s+(.+)$", re.S),
     build_unless),

    # "… because …"
    ("because",
     re.compile(r"(?i)^(.+?)\s+\bbecause\b\s+(.+)$", re.S),
     build_because),

    # "… except when/if …" / "… except …"
    ("except",
     re.compile(
         r"(?i)^(.+?)\s+\bexcept(?:\s+(?:when|if))?\b\s+(.+)$", re.S),
     build_except),

    # "… provided that …" / "… provided …" / "… as long as …"
    ("provided_that",
     re.compile(
         r"(?i)^(.+?)\s+\b(?:provided\s+that|provided|as\s+long\s+as)\b\s+(.+)$",
         re.S),
     build_provided_that),

    # "… when/whenever/every time/each time …" (consequent-first
    # temporal/conditional) — after leading If/When patterns so
    # "When X, Y" / "Every time X, Y" is not captured here instead.
    ("when_reverse",
     re.compile(
         r"(?i)^(" + _MODAL_SUBJECT + r".+?)\s+\bwhen\b\s+(.+)$", re.S),
     build_when_reverse),

    # "… whenever/every time/each time …" (consequent-first) -- same
    # reading as when_reverse, kept as its own pattern (rather than folded
    # into when_reverse's alternation) so the lookahead guard below only
    # touches these three new synonyms and leaves plain "when" -- already
    # battle-tested -- completely untouched.
    ("every_time_reverse",
     re.compile(
         r"(?i)^(" + _MODAL_SUBJECT + r".+?)"
         r"\s+\b(?:whenever|every\s+time|each\s+time)\b\s+"
         + _NOT_FOLLOWED_BY_ANOTHER_CONDITION_WORD
         + r"(.+)$", re.S),
     build_when_reverse),

    # "…, for example …" / "… e.g. …" — elaboration, not a new conditional
    ("for_example",
     re.compile(
         r"(?i)^(.+?)[,;]?\s+\b(?:for\s+example|e\.g\.?|including)\b[,:]?\s+(.+)$",
         re.S),
     build_for_example),

    # "… as a result of …"  – treat as causal modifier, keep as single atomic
    # (splitting it usually produces worse chunks than leaving it whole)
    # Intentionally omitted from the cascade; the phrase stays inside its parent.

    # "You can/may/must only X if Y" — necessity, not sufficiency.
    # Must come before modal_if / modal_if_or: those only block the consecutive
    # token pair "only if" via (?<!only\s), so "can only … if …" would otherwise
    # be classified as plain enables and yield false-positive VALID findings.
    # _MODAL_SUBJECT already consumes the modal verb (… can/may/must), so the
    # next token we look for is just "only".
    ("modal_only_if",
     re.compile(
         r"(?i)^(" + _MODAL_SUBJECT + r"\s+only\b.+?)"
         r"\s+\bif\b,?\s+(.+)$",
         re.S,
     ),
     build_modal_only_if),

    # "[consequent] if A, or if B[, or if C …]" — disjunctive antecedent.
    # Must be tried before plain modal_if (which only knows how to peel off
    # a single "if" and would otherwise nest the second "if" as a fresh,
    # wrongly-scoped condition instead of an alternative to the first).
    ("modal_if_or",
     re.compile(r"(?i)^(" + _MODAL_SUBJECT + r".+?)\s+(?<!only\s)\bif\b,?\s+(.+?\bor\s+if\b.+)$", re.S),
     build_modal_if_disjunctive),

    # "You (and your partner) may/can/must/will/could/do … if …"
    #
    # "if,?\s+" (not "if\s+"): a comma commonly follows "if" when a
    # parenthetical/temporal clause is inserted before the antecedent's main
    # content ("… will not be affected if, before 15 May 2019, you: …",
    # dev-13). Without the optional comma, \bif\b\s+ fails to match at that
    # first "if" (the very next character is "," not whitespace) and the
    # engine keeps extending the lazy X-group past it looking for a later
    # "if" that IS followed directly by whitespace — silently matching the
    # wrong "if" as the split point and misassigning consequent/antecedent.
    ("modal_if",
     re.compile(r"(?i)^(" + _MODAL_SUBJECT + r".+?)\s+(?<!only\s)\bif\b,?\s+(.+)$", re.S),
     build_reverse_implication),

    # Deontic / eligibility lists: "… must: A; B; C", "to be eligible you must: …",
    # "you'll need to provide: …", "… have: A; B; C".  MUST be tried before the
    # generic colon_list so these become real implication nodes (necessity)
    # instead of bare list nodes that later collapse to TRUE→outcome or zero sinks.
    ("must_list",
     re.compile(
         r"(?i)^("
         r".{0,100}?\b(?:must|have\s+to|need\s+to(?:\s+provide)?)\b"
         r"|.{0,100}?\b(?:to\s+be\s+eligible|you(?:'ll|\s+will)?\s+need(?:\s+to(?:\s+provide)?)?)\b"
         r"|.{0,80}?\b(?:you\s+need|you'll\s+need|you\s+will\s+need)\b"
         r"|.{0,60}?\bhave\b"
         r")"
         r"\s*:\s*(.+)$",
         re.S,
     ),
     build_must_list),

    # colon-introduced lists  (only when the tail is reasonably short / list-like)
    #
    # The generic .{10,120}? head excludes bare subject pronouns/role-nouns
    # ("you:", "we:", "they:", "the donor:") -- anything under 10 chars.
    # That's the dominant shape for "X if you: [branch A]; [branch B]"
    # eligibility-exemption text (dev-72): the outer "if" pattern correctly
    # peels off "you: ..." as the antecedent, but analyse() had no pattern
    # that would split ITS content further, so the whole multi-branch
    # antecedent became one opaque, unparseable atomic clause handed to
    # the LLM as a single call. Recognizing the short closed-class head
    # lets it split into list items like any other colon list instead.
    ("colon_list",
     re.compile(
         r"(?i)^("
         r"you|we|they|he|she|it|i"
         r"|the\s+donor|the\s+applicant|the\s+claimant"
         r"|.{10,120}?"
         r"):\s*(.+)$",
         re.S,
     ),
     build_list_colon),
]


def analyse(text: str, depth: int = 0) -> Node:
    # A trailing bare colon with nothing after it is a list/definition head
    # whose body never arrived -- e.g. an evidence span truncated right
    # after "You can get the reduced rate on:". _clean() strips the colon
    # below (so `text` looks like a plain declarative sentence by the time
    # any pattern or the final fallback sees it), so capture this *before*
    # cleaning. colon_list / must_list still get first shot at it above --
    # this only matters if nothing recognises a list body and it falls all
    # the way through to the atomic fallback.
    dangling_colon_head = bool(re.search(r":\s*$", text))
    text = _clean(text)
    if not text or depth > 5:
        return Node("atomic", text)

    # 1. try the ordered pattern table
    # (every pattern is anchored with ^, so re.match already covers what
    # re.search would find — no separate search() fallback needed)
    for name, pat, builder in _PATTERNS:
        m = pat.match(text)
        if m:
            try:
                node = builder(m, text, depth)
                if node and node.type != "atomic":
                    return node
            except Exception:
                _log.debug("builder %r raised on %r", name, text, exc_info=True)
                continue

    # 2. top-level conjunction / disjunction
    # Never let an unrecognised leading "if …" fall through to a flat
    # conjunction/disjunction split: that would silently discard the
    # conditional (e.g. "If A and B, you must C" losing its "if" entirely).
    # If none of the if_* patterns above matched, leave it atomic instead —
    # the whole clause still reaches the LLM intact, just unsplit.
    if not re.match(r"(?i)^if\b", text):
        conj = build_conjunction(text, depth)
        if conj and len(conj.children) >= 2:
            return conj
        disj = build_disjunction(text, depth)
        if disj and len(disj.children) >= 2:
            return disj

    # 3. quantified-looking phrases
    q = re.match(
        r"(?i)^(all|every|any|anyone who|everybody who|no(?:body)?|some)\b\s+(.+)$", text
    )
    if q:
        quant = q.group(1).lower()
        negated_existential = quant in ("no", "nobody")
        existential = quant == "some"
        if existential:
            recipe, symbol = "∃x. ({0})", "∃"
        elif negated_existential:
            recipe, symbol = "¬∃x. ({0})", "¬∃"
        else:
            recipe, symbol = "∀x. ({0})", "∀"
        return Node(
            type="quantified",
            surface=text,
            children=[analyse(q.group(2), depth + 1)],
            connectors=[q.group(1)],
            recipe=recipe,
            meta={
                "quantifier": quant,
                "symbol": symbol,
            },
        )

    # 4. fallback – atomic
    # Tag a dangling list/definition head so trees_to_llm_jobs() assigns it
    # role="list_head" instead of "root": relation_rules.atom_to_expr()
    # already suppresses list_head atoms (never compiles them into a rule),
    # which is exactly right here -- a promised-but-missing list body must
    # not be treated as a self-contained, unconditional action/fact. Without
    # this tag it was falling through as a bare root clause and compiling
    # to "WHEN TRUE ASSERT TRUE IMPLIES <action>" -- a soundness bug, verified
    # against the dev-119 bench trace (root cause of that item's false
    # positive). NOTE: dev-125 and dev-216 hit the same "TRUE IMPLIES action"
    # symptom via different paths (an implicit-subject sentence with no
    # discourse marker at all, and an action-only conjunct that isn't tied
    # back to its conjunction's guard) -- this fix does not cover those; they
    # need separate patches.
    meta = {"pattern": "dangling_colon_head"} if dangling_colon_head else {}
    return Node("atomic", text, meta=meta)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def process_text(text: str) -> list[Node]:
    """Full pipeline: normalise → sentences → analyse each → return trees."""
    sentences = split_sentences(text)
    trees = []
    for sent in sentences:
        tree = analyse(sent)
        # attach the list of LLM chunks (leaves)
        tree.chunks = tree.all_chunks()
        trees.append(tree)
    return trees


def _role_for_child(parent: Node, index: int) -> str:
    """Map (parent.type, child index) → discourse role for atom formalization."""
    if parent.type == "implication":
        return "antecedent" if index == 0 else "consequent"
    if parent.type == "exception":
        return "main" if index == 0 else "exception"
    if parent.type == "elaboration":
        return "general" if index == 0 else "example"
    if parent.type == "list":
        return "list_head" if index == 0 and parent.meta.get("head") else "list_item"
    if parent.type in ("conjunction", "disjunction"):
        return "conjunct" if parent.type == "conjunction" else "disjunct"
    if parent.type == "quantified":
        return "scope"
    return "child"



def _is_pure_list_intro(surface: str) -> bool:
    """True when a dangling-colon clause is only a list/definition head.

    Pure intros are short or formulaic ("To set out:", "The following apply:",
    "The court will send you:") and must not compile as self-contained
    rules. Longer surfaces that already assert a timed or modal fact before
    the colon are treated as ordinary root clauses even if the trailing list
    body was truncated from the evidence span.
    """
    s = (surface or "").strip().rstrip(":").strip()
    if not s:
        return True
    words = s.split()
    if len(words) <= 8:
        return True
    low = s.lower()
    # Formulaic openers with no independent claim before the list.
    if re.match(
        r"^(?:the following|as follows|to set out|including|for example|"
        r"these include|as set out below)\b",
        low,
    ):
        return True
    # Truncated "will send you:" / "will include:" style heads without an
    # object that completes the claim.
    if re.search(
        r"\b(?:will|shall|must|may)\s+(?:send|give|provide|include|set out)\s+you\s*$",
        low,
    ):
        return True
    return False


def trees_to_llm_jobs(trees: list[Node]) -> list[dict]:
    """
    Produce a list of independent LLM jobs.

    Each job carries discourse context so the atom formalizer knows *how*
    the clause participates in the parent relation:
      - parent_type / parent_connectors / discourse  (the relation)
      - role  (antecedent | consequent | exception | example | …)
      - path  (for reconstruction)
    """
    jobs = []
    for t_idx, tree in enumerate(trees):
        def walk(
            node: Node,
            path: str,
            parent: Node | None = None,
            child_index: int = 0,
            inherited_role: str | None = None,
            t_idx: int = t_idx,
        ):
            if node.is_leaf():
                parent_type = parent.type if parent else ""
                parent_connectors = list(parent.connectors) if parent else []
                discourse = ""
                if parent:
                    discourse = (parent.meta or {}).get("discourse") or ""
                    if not discourse and parent_connectors:
                        # Prefer the logical connective over a leading modal.
                        # e.g. connectors=["need","before"] → "before", not "need".
                        preferred = (
                            "before", "unless", "except", "except when",
                            "except if", "only if", "provided that",
                            "provided", "as long as", "because", "when",
                            "if", "then", "or", "and", "for example", "must",
                        )
                        lower_map = {c.lower(): c for c in parent_connectors}
                        for pref in preferred:
                            if pref in lower_map:
                                discourse = lower_map[pref]
                                break
                        if not discourse:
                            discourse = parent_connectors[-1]
                if parent:
                    role = inherited_role or _role_for_child(parent, child_index)
                elif (node.meta or {}).get("pattern") == "dangling_colon_head":
                    # Top-level sentence ends with ":" but the list body was
                    # never captured (common in ConditionalQA evidence spans
                    # that truncate mid-list). Pure list intros ("To set out:",
                    # "The court will send you:") must stay list_head so they
                    # are not compiled as unconditional TRUE→action (dev-119).
                    # Substantive clauses that already state a complete fact
                    # before the colon ("Within 10 days ... the court will
                    # send you a case number and a date for a meeting to set
                    # out:") must still reach the LLM as root -- skipping
                    # them yields an empty policy unit and a silent
                    # DEFERRED with zero LLM calls (dev-0 regression).
                    role = inherited_role or (
                        "list_head"
                        if _is_pure_list_intro(node.surface)
                        else "root"
                    )
                else:
                    role = inherited_role or "root"
                jobs.append({
                    "id": f"s{t_idx}_{path}",
                    "sentence_index": t_idx,
                    "path": path,
                    "clause": node.surface.replace(LIST_ITEM_BREAK, " "),
                    "parent_type": parent_type,
                    "parent_connectors": parent_connectors,
                    "discourse": discourse,
                    "role": role,
                    "pattern": (parent.meta or {}).get("pattern", "") if parent else "",
                    "prompt": (
                        "Translate the following English clause into a formal-logic atom "
                        "(or a tiny formula). Keep quantifiers, negations and predicates. "
                        "Do not add extra implications.\n\n"
                        f"Discourse: {discourse or 'none'} (role={role})\n"
                        f"Clause: \"{node.surface.replace(LIST_ITEM_BREAK, ' ')}\""
                    ),
                })
            else:
                # Propagate implication/exception roles through intermediate
                # conjunction/disjunction nodes so list items under a must:
                # antecedent still get role=antecedent (not bare "conjunct").
                my_role = inherited_role
                if parent is not None and my_role is None:
                    my_role = _role_for_child(parent, child_index)
                for i, child in enumerate(node.children):
                    walk(
                        child,
                        f"{path}.{i}" if path else str(i),
                        parent=node,
                        child_index=i,
                        inherited_role=my_role if node.type in (
                            "conjunction", "disjunction"
                        ) else None,
                    )
        walk(tree, "")
    return jobs


def reconstruct(tree: Node, answers: dict) -> str:
    """
    answers: mapping from path-string → FOL fragment returned by the LLM.
    Walks the tree applying each node's recipe.
    """
    def rec(node: Node, path: str) -> str:
        if node.is_leaf():
            return answers.get(path, f"⟦{node.surface}⟧")
        child_fols = [rec(c, f"{path}.{i}" if path else str(i))
                      for i, c in enumerate(node.children)]
        if node.recipe:
            try:
                return node.recipe.format(*child_fols)
            except Exception:
                return f"({ ' ∧ '.join(child_fols) })"
        return f"({ ' ∧ '.join(child_fols) })"
    return rec(tree, "")


# ---------------------------------------------------------------------------
# Demo / CLI
# ---------------------------------------------------------------------------

def demo(text: str, max_sentences: int = 12) -> None:
    trees = process_text(text)
    print(f"=== {len(trees)} sentences detected (showing first {max_sentences}) ===\n")
    for i, t in enumerate(trees[:max_sentences]):
        print(f"--- sentence {i} ---")
        print(t.surface[:180] + ("…" if len(t.surface) > 180 else ""))
        print("structure:")
        print(json.dumps(t.to_dict(), indent=2, ensure_ascii=False))
        print("LLM chunks:")
        for c in t.chunks:
            print(f"  • {c}")
        print()


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else "input.txt"
    try:
        raw = open(path, encoding="utf-8", errors="replace").read()
    except FileNotFoundError:
        sys.exit(f"Input file not found: {path!r}\nUsage: python {sys.argv[0]} <input.txt>")
    demo(raw, max_sentences=15)
