"""Policy vocabulary ontology loading and symbol normalisation."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import bootstrap, console, state

# ── Condition / Action / Relation IR → deterministic PolicyUnit ───────────────

# ---------------------------------------------------------------------------
# Vocabulary ontology + deterministic normalization
# ---------------------------------------------------------------------------

_VOCAB_ONTOLOGY_PATHS = (
    bootstrap._BENCH_DIR / "policy_vocab.json",
    bootstrap._BENCH_DIR.parent / "policy_vocab.json",
    Path.cwd() / "policy_vocab.json",
    Path.cwd() / "bench" / "policy_vocab.json",
)


def _load_vocab_ontology(path: Path | None = None) -> dict:
    """Load domain concept inventory (labels → symbol_id) from JSON."""
    if path is None and state._VOCAB_CACHE is not None:
        return state._VOCAB_CACHE
    candidates = [path] if path is not None else list(_VOCAB_ONTOLOGY_PATHS)
    data: dict = {"concepts": {}, "keyword_buckets": {}}
    for cand in candidates:
        if cand is None:
            continue
        try:
            if cand.is_file():
                data = json.loads(cand.read_text(encoding="utf-8"))
                break
        except Exception:
            continue
    if path is None:
        state._VOCAB_CACHE = data
    return data


def _ontology_label_index(
    ontology: dict,
) -> tuple[dict[str, str], dict[str, str], dict, dict[tuple[str, str], str]]:
    """Build lowercase-label → symbol_id maps split by role + keyword buckets.

    Also returns ``act_mod_index`` mapping ``(label, modality) → symbol_id``
    so action lookups can prefer a same-modality concept when both
    ``may_X`` and ``must_not_X`` share English labels.
    """
    from app.dsl.deontic import deontic_split

    cond: dict[str, str] = {}
    act: dict[str, str] = {}
    act_mod: dict[tuple[str, str], str] = {}
    for sid, meta in (ontology.get("concepts") or {}).items():
        role = (meta.get("role") or "").lower()
        target = cond if role == "condition" else act if role == "action" else None
        if target is None:
            continue
        parts = deontic_split(sid) if role == "action" else None
        mod = parts[0] if parts else "may"
        for lab in meta.get("labels") or []:
            key = re.sub(r"\s+", " ", str(lab).lower().strip())
            if key:
                target[key] = sid
                if role == "action":
                    act_mod[(key, mod)] = sid
        target[sid.lower()] = sid
        if role == "action":
            act_mod[(sid.lower(), mod)] = sid
        disp = (meta.get("display") or "").lower().strip()
        if disp:
            target[disp] = sid
            if role == "action":
                act_mod[(disp, mod)] = sid
    buckets = ontology.get("keyword_buckets") or {}
    return cond, act, buckets, act_mod


def _slug_label(label: str) -> str:
    # Keep benchmark/vocabulary fallback identity identical to the production
    # composer: ignore orthographic punctuation, but hash characters whose
    # removal could change meaning (>=, >, %, currency, /, &, non-ASCII, ...).
    from app.policy_builder.relation_rules import slug_label  # noqa: PLC0415

    return slug_label(label)


def _match_label_to_concept(
    label: str,
    *,
    role: str,
    cond_index: dict[str, str],
    act_index: dict[str, str],
    buckets: dict | None = None,  # unused — kept for call-site compat; never keyword-maps
    modality: str = "may",
    act_mod_index: dict | None = None,
) -> str:
    """Map label → symbol_id.

    Only uses the *learned/loaded ontology* (exact + soft substring on listed
    labels). Does **not** apply domain keyword heuristics. Unknown labels get
    a deterministic slug from the text itself.

    For actions, modality is part of the identity: a hit on a permission
    symbol is never reused for a prohibition (or vice versa). Prefer an
    exact (label, modality) ontology entry when available; otherwise align
    any hit's deontic prefix to the requested modality.
    """
    from app.dsl.deontic import apply_deontic_prefix, deontic_split, normalize_modality

    key = re.sub(r"\s+", " ", (label or "").lower().strip())
    key = key.replace("'", "'").replace("'", "'")
    index = cond_index if role == "condition" else act_index

    if role == "action":
        mod = normalize_modality(modality)
        if act_mod_index:
            if (key, mod) in act_mod_index:
                return act_mod_index[(key, mod)]
            for (alias, alias_mod), sid in act_mod_index.items():
                if alias_mod != mod or len(alias) < 4:
                    continue
                if alias in key or key in alias:
                    return sid
        # Fall back to label index, but never keep a conflicting modality.
        if key in index:
            return apply_deontic_prefix(index[key], mod)
        for alias, sid in index.items():
            if len(alias) < 4:
                continue
            if alias in key or key in alias:
                return apply_deontic_prefix(sid, mod)
        slug = _slug_label(label)
        return apply_deontic_prefix(slug, mod)

    if key in index:
        return index[key]
    for alias, sid in index.items():
        if len(alias) < 4:
            continue
        if alias in key or key in alias:
            return sid

    slug = _slug_label(label)
    if not slug.startswith(("has_", "is_")):
        slug = f"has_{slug}" if slug else "has_condition"
    return slug


def _canonical_group_id(label: str) -> str:
    """Deterministic group_id from a role phrase (e.g. 'people named on the
    permit' -> 'people_named_on_the_permit'). No domain table."""
    slug = _slug_label(label)
    return (slug or "group")


def _canonical_attribute_id(label: str) -> str:
    """Deterministic Bool attribute name scoped to a group (e.g. 'has consented'
    -> 'has_consented'). No domain table."""
    slug = _slug_label(label)
    if not slug.startswith(("has_", "is_")):
        slug = f"has_{slug}" if slug else "has_attribute"
    return slug


# Back-compat wrappers used elsewhere in the file
def _canonical_condition_id(label: str) -> str:
    ont = _load_vocab_ontology()
    cond, act, buckets, act_mod = _ontology_label_index(ont)
    return _match_label_to_concept(
        label, role="condition", cond_index=cond, act_index=act, buckets=buckets
    )


def _canonical_action_id(label: str, modality: str = "may") -> str:
    ont = _load_vocab_ontology()
    cond, act, buckets, act_mod = _ontology_label_index(ont)
    return _match_label_to_concept(
        label,
        role="action",
        cond_index=cond,
        act_index=act,
        buckets=buckets,
        modality=modality,
        act_mod_index=act_mod,
    )


_STOPWORDS = frozenset({
    "a", "an", "the", "of", "to", "for", "in", "on", "and", "or", "you",
    "your", "his", "her", "their", "from", "with", "some", "any", "be",
    "is", "are", "was", "were", "get", "got", "has", "have", "had",
})

# Words that flag a label as being about a SPECIFIC OTHER PERSON rather than
# the implicit default subject (the claimant/applicant themself). "you"/
# "your"/"his"/"her"/"their" are stripped as stopwords above, so two labels
# that differ only in WHOSE fact they state -- e.g. "has reached the
# eligibility age" (the applicant) vs "partner is under the eligibility
# age" (a different person) -- can still hit a high token-Jaccard score on
# the shared age predicate with nothing left to tell them
# apart. Exactly this kind of pair has scored 0.5 Jaccard, the
# in-batch clustering threshold, and merged two different people's facts
# into one symbol. _cluster() below refuses to merge two items whose
# labels mention different sets of these markers.
_DISTINCT_SUBJECT_MARKERS = frozenset({
    "partner", "spouse", "husband", "wife", "civil partner",
    "child", "children", "son", "daughter", "stepchild",
    "parent", "parents", "guardian", "carer",
    "employer", "landlord", "sponsor", "appointee",
    "donor", "attorney", "dependant", "dependent",
    "joint applicant", "co-applicant", "coapplicant",
    "other person", "another person", "someone else",
})


def _subject_markers(label: str) -> frozenset:
    """Which _DISTINCT_SUBJECT_MARKERS phrases appear in this raw label."""
    low = f" {(label or '').lower()} "
    return frozenset(m for m in _DISTINCT_SUBJECT_MARKERS if f" {m} " in low or low.startswith(f"{m} ") or low.rstrip().endswith(f" {m}"))


# NOTE: degree/amount used to have its own phrase-list guard here
# (_DISTINCT_DEGREE_MARKERS / _degree_markers, added because "pay
# VAT" and "pay reduced VAT" share every other token, scoring 0.667
# token-Jaccard -- above the 0.5 merge threshold -- and _cluster() below
# collapsed them onto one symbol, asserting a full VAT exemption for what
# was actually only a partial discount, a genuine soundness bug since the
# wrong symbol_id reaches Z3). That list has been retired and folded into
# the general _DISTINGUISHING_MODIFIER_TOKENS / _token_diff_distinguishes
# mechanism below: every degree word it named ("reduced", "partial",
# "full", "half", "double", "increased", "decreased", "lower", "higher",
# "additional", "extra", "minimum", "maximum", "discounted", "part") is
# now a plain member of that token set, and its temporal cousins
# ("backdated", "advance", "interim", "temporary", "provisional") already
# lived there too. Its two multi-word entries ("standard rate", "zero
# rate"/"zero-rated") aren't literal single tokens, but their meaningful
# component words ("standard", "zero") are members, and the tokenizer
# below splits the hyphen in "zero-rated" into "zero" + "rated" anyway --
# so a label pair differing only on "standard rate" vs "zero rate" still
# has a distinguishing token in the symmetric diff. Confirmed this
# subsumption doesn't regress the degree regression tests before
# retiring the list (see test_arc_bench_vocab.py). Kept separate:
# _DISTINCT_SUBJECT_MARKERS above, and the action-modality/
# condition-polarity guard further down -- neither is a "modifier word"
# in this sense (one names WHO the fact is about, the other is a
# structured field, not a token), so folding them into this list would be
# a bad unification rather than a clean one.


def _label_tokens(label: str) -> frozenset:
    s = re.sub(r"[^a-z0-9\s]+", " ", (label or "").lower())
    return frozenset(tok for tok in s.split() if tok and tok not in _STOPWORDS)


def _token_jaccard(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


# Tokens that, when present in one label but not the other (token-level
# symmetric difference), mean the two labels assert different facts even
# if Jaccard is high. This is the general rule O recommended in place of
# enumerating a new phrase list per crash: covers temporal qualifiers and
# degree/amount words (this set is the superset that _DISTINCT_DEGREE_
# MARKERS was folded into -- see the note above _label_tokens) as a
# single "modifier" word class, checked by symmetric token-diff rather
# than by phrase-matching each label separately. Numbers are handled
# separately via digit detection (not a list at all) so "at least 50
# employees" never merges with "at least 5 employees" regardless of
# whether the specific numbers involved were ever seen before.
# _DISTINCT_SUBJECT_MARKERS remains a separate phrase-level guard --
# multi-word referent phrases ("civil partner", "joint applicant") don't
# decompose safely into single tokens (e.g. "other"/"another"/"co" alone
# are too generic to be reliable signals), and WHO a fact is about is a
# different phenomenon from WHAT/WHEN it asserts, so unifying it here
# would be a forced, not a clean, consolidation.
_DISTINGUISHING_MODIFIER_TOKENS = frozenset({
    # Temporal / ordering
    "before", "after", "during", "prior", "subsequent", "backdated",
    "advance", "interim", "temporary", "provisional", "previous",
    "former", "current", "future", "past", "ongoing", "retrospective",
    "retroactive", "ahead", "earlier", "later", "already", "yet",
    # Negation / modal / exclusivity scope in the label TEXT itself (the
    # structured modality/polarity FIELDS are guarded separately, below
    # in _cluster -- this only catches negation words an LLM left inline
    # in a label instead of moving into the modality/polarity field).
    "not", "never", "no", "none", "without", "except", "unless",
    "only", "solely", "exclusively", "cannot", "must", "shall",
    # Degree / amount (subsumes the retired _DISTINCT_DEGREE_MARKERS)
    "reduced", "partial", "part", "full", "half", "double", "increased",
    "decreased", "lower", "higher", "additional", "extra", "minimum",
    "maximum", "discounted", "zero", "standard",
})


def _is_number_token(tok: str) -> bool:
    """True if the token contains a digit (thresholds, counts, rates)."""
    return any(c.isdigit() for c in tok)


def _token_diff_distinguishes(a: frozenset, b: frozenset) -> bool:
    """True when the symmetric token diff contains a number or modifier.

    Blocks high-Jaccard false merges such as:
      - "claim backdated" vs "claim"  (temporal)
      - "at least 50 employees" vs "at least 5 employees"  (numeric)
      - residual single-token degree/negation differences not already
        caught by the phrase-level subject/degree marker sets.
    """
    diff = a ^ b
    if not diff:
        return False
    for tok in diff:
        if _is_number_token(tok) or tok in _DISTINGUISHING_MODIFIER_TOKENS:
            return True
    return False


# Negation/modal scope, structured-field version -- ACTIONS ONLY. A prior
# downstream fix already addressed one specific must/must_not symbol-id collision
# (in atom_to_expr, relation_rules.py -- see the comment there), but that
# downstream correction only handles the case where the *merged* id
# happens to land on the must_not-prefixed form; a merge that lands on
# the plain form instead has no equivalent correction and silently
# reasserts the wrong obligation. The robust fix is not to let the merge
# happen in the first place when the action's STRUCTURED modality field
# differs -- this is the same failure shape as subject/degree (two
# genuinely different facts share enough wording to score high
# token-Jaccard), just on an axis that lives in a field rather than the
# label text, so raw label wording can be identical on both sides:
#   {"label": "pay VAT", "modality": "must_not"}
#   {"label": "pay the VAT", "modality": "must"}
# This pair scores 1.0 token-Jaccard on labels differing only by a
# stopword, and neither the subject phrase guard nor the token-diff guard
# above can see a field. must/must_not/may are three genuinely different
# deontic facts here (_match_label_to_concept bakes modality into the
# symbol_id prefix for any novel action label -- "not obligated to pay"
# and "obligated to not pay" are not each other's negation), so
# _cluster() refuses to merge two ACTION items whose modality differs,
# same mechanism as the other guards.
#
# Deliberately NOT extended to conditions/polarity: unlike modality,
# polarity never participates in a condition's symbol_id at all --
# _match_label_to_concept(role="condition") doesn't even look at it, and
# the atom-extraction contract requires the SAME positive-form label for
# a fact and its negation ("Always write label in POSITIVE form; put
# negation in polarity"), with atom_to_expr() wrapping not_ref(sid)
# purely from the per-atom polarity field downstream, independent of
# whatever symbol_id ended up assigned. Sharing one symbol_id between
# "has reached the eligibility age" (positive) and the same label
# (negative) is therefore correct by design, not a collision -- adding a
# polarity guard here would force the SAME predicate into two
# symbol_ids, i.e. manufacture exactly the recall-damaging duplicate
# other agents are separately investigating (see Task 2 write-up), not
# fix a soundness bug.
def _negation_scope(item: dict, role: str) -> str:
    """Normalized modality for action items; conditions are unguarded."""
    if role != "action":
        return ""
    mod = str(item.get("modality") or "may").lower()
    return mod if mod in ("may", "must", "must_not") else "may"


def _normalize_vocabulary(
    answers: dict,
    *,
    ontology_path: Path | None = None,
    use_embeddings: bool = False,
) -> dict:
    """Collapse synonym English labels → one symbol_id *within this run*.

    Order (no domain keyword leakage):
      1. Provisional id per label = ontology exact/soft hit, else content slug.
      2. Optional embedding NN only against *ontology* seeds (if any exist).
      3. In-batch Jaccard clustering within role — merge paraphrases seen together.
      4. Cluster representative = ontology id if any member has one, else slug of
         the shortest label in the cluster.

    Returns label→symbol_id; metrics under key "_metrics".
    """
    ontology = _load_vocab_ontology(ontology_path)
    cond_index, act_index, buckets, act_mod_index = _ontology_label_index(ontology)
    known = set(cond_index.values()) | set(act_index.values()) | set(act_mod_index.values())

    cond_items: list = []
    act_items: list = []
    for _jid, ans in answers.items():
        if not isinstance(ans, dict):
            continue
        c = ans.get("condition")
        if isinstance(c, dict) and (c.get("label") or "").strip():
            cond_items.append(c)
        a = ans.get("action")
        if isinstance(a, dict) and (a.get("label") or "").strip():
            act_items.append(a)

    label_to_sid: dict = {}
    metrics = {
        "conditions": 0,
        "actions": 0,
        "ontology_hits": 0,
        "novel_slugs": 0,
        "batch_merges": 0,
        "embed_hits": 0,
    }

    def _provisional(label: str, role: str, modality: str = "may") -> str:
        return _match_label_to_concept(
            label,
            role=role,
            cond_index=cond_index,
            act_index=act_index,
            buckets=buckets,
            modality=modality,
            act_mod_index=act_mod_index,
        )

    for c in cond_items:
        lab = (c.get("label") or "").strip()
        sid = _provisional(lab, "condition")
        metrics["conditions"] += 1
        if sid in known:
            metrics["ontology_hits"] += 1
        else:
            metrics["novel_slugs"] += 1
        c["symbol_id"] = sid
        label_to_sid[lab.lower()] = sid

    for a in act_items:
        lab = (a.get("label") or "").strip()
        mod = a.get("modality") or "may"
        sid = _provisional(lab, "action", mod)
        metrics["actions"] += 1
        if sid in known:
            metrics["ontology_hits"] += 1
        else:
            metrics["novel_slugs"] += 1
        a["symbol_id"] = sid
        label_to_sid[lab.lower()] = sid

    if use_embeddings and (cond_index or act_index):
        try:
            metrics["embed_hits"] = _embedding_link_novel(
                cond_items, act_items, ontology, label_to_sid
            )
        except Exception as exc:
            console.warn(f"vocab embedding link skipped: {exc}")

    def _cluster(items: list, role: str) -> int:
        """Merge items whose labels share Jaccard ≥ 0.5; pick stable rep id."""
        if len(items) < 2:
            return 0
        parent = list(range(len(items)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(i: int, j: int) -> None:
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[rj] = ri

        toks = [_label_tokens(it.get("label") or "") for it in items]
        subjects = [_subject_markers(it.get("label") or "") for it in items]
        scopes = [_negation_scope(it, role) for it in items]
        merges = 0
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                if subjects[i] != subjects[j]:
                    # Different (or differently-absent) distinct-subject
                    # markers -- e.g. one label is about "partner", the
                    # other mentions no other person at all. Never merge
                    # regardless of Jaccard score: these are facts about
                    # different people even when the predicate wording
                    # overlaps heavily.
                    continue
                if scopes[i] != scopes[j]:
                    # Structured-field guard, actions only: modality
                    # (may/must/must_not) differs -- e.g. one item is
                    # "must_not pay VAT", the other "must pay VAT". Labels
                    # can be near-identical or even byte-identical here, so
                    # no label-token check could ever catch this. Never
                    # merge regardless of Jaccard score: these are three
                    # distinct deontic facts, not negations of one another.
                    # (Always false for conditions -- see _negation_scope.)
                    continue
                # General token-diff guard: numbers or modifier-class tokens
                # present in only one label (temporal, degree, or negation
                # words left inline in the label text) block the merge even
                # when Jaccard ≥ 0.5. Layers on top of the phrase-level
                # subject guard and the structured-field scope guard above.
                if _token_diff_distinguishes(toks[i], toks[j]):
                    continue
                if _token_jaccard(toks[i], toks[j]) >= 0.5:
                    if find(i) != find(j):
                        merges += 1
                    union(i, j)

        groups: dict[int, list[int]] = {}
        for i in range(len(items)):
            groups.setdefault(find(i), []).append(i)

        for members in groups.values():
            if len(members) < 2 and items[members[0]].get("symbol_id") in known:
                continue
            # Representative: prefer ontology id; else slug of shortest label
            rep = None
            for mi in members:
                sid = items[mi].get("symbol_id") or ""
                if sid in known:
                    rep = sid
                    break
            if rep is None:
                best = min(members, key=lambda mi: len(items[mi].get("label") or ""))
                lab = (items[best].get("label") or "").strip()
                mod = items[best].get("modality") or "may"
                rep = _provisional(lab, role, mod)
            for mi in members:
                items[mi]["symbol_id"] = rep
                lab = (items[mi].get("label") or "").strip().lower()
                if lab:
                    label_to_sid[lab] = rep
        return merges

    metrics["batch_merges"] += _cluster(cond_items, "condition")
    metrics["batch_merges"] += _cluster(act_items, "action")

    label_to_sid["_metrics"] = metrics  # type: ignore[assignment]
    return label_to_sid


def _embedding_link_novel(
    cond_items: list,
    act_items: list,
    ontology: dict,
    label_to_sid: dict,
) -> int:
    """Optional local embedding nearest-neighbor for residual novel labels.

    Requires sentence-transformers; no-op if missing. Deterministic given a
    frozen model: highest cosine above threshold wins.
    """
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "sentence-transformers not installed; pass without --vocab-embed"
        ) from exc

    model = SentenceTransformer("all-MiniLM-L6-v2")
    concepts = ontology.get("concepts") or {}
    # Seed one text per concept: display + first labels
    seed_ids: list[str] = []
    seed_texts: list[str] = []
    for sid, meta in concepts.items():
        parts = [meta.get("display") or sid]
        parts.extend((meta.get("labels") or [])[:4])
        seed_ids.append(sid)
        seed_texts.append(" ; ".join(parts))
    if not seed_ids:
        return 0
    seed_vecs = model.encode(seed_texts, normalize_embeddings=True)

    hits = 0
    threshold = 0.55

    def _link(items: list, role: str) -> None:
        nonlocal hits
        for it in items:
            sid = it.get("symbol_id") or ""
            # only relink novel slugs
            if sid in concepts:
                continue
            lab = (it.get("label") or "").strip()
            if not lab:
                continue
            if (concepts.get(sid) or {}).get("role") and (concepts[sid]["role"] != role):
                continue
            vec = model.encode([lab], normalize_embeddings=True)[0]
            scores = seed_vecs @ vec
            # role filter on candidates
            best_i, best_s = -1, -1.0
            for i, cand in enumerate(seed_ids):
                if (concepts.get(cand) or {}).get("role") != role:
                    continue
                if role == "action":
                    from app.dsl.deontic import deontic_split, normalize_modality
                    item_mod = normalize_modality(it.get("modality") or "may")
                    cand_parts = deontic_split(cand)
                    if cand_parts is not None and cand_parts[0] != item_mod:
                        continue
                if float(scores[i]) > best_s:
                    best_s = float(scores[i])
                    best_i = i
            if best_i >= 0 and best_s >= threshold:
                new_sid = seed_ids[best_i]
                it["symbol_id"] = new_sid
                label_to_sid[lab.lower()] = new_sid
                hits += 1

    _link(cond_items, "condition")
    _link(act_items, "action")
    return hits


def _resolve_vocab_write_path(ontology_path: Path | None) -> Path:
    """Prefer explicit path, else first existing search hit, else create next to script."""
    if ontology_path is not None:
        return ontology_path
    for cand in _VOCAB_ONTOLOGY_PATHS:
        try:
            if cand.is_file():
                return cand
        except Exception:
            continue
    return bootstrap._BENCH_DIR / "policy_vocab.json"


def _role_from_symbol_id(symbol_id: str) -> str:
    sid = (symbol_id or "").lower()
    if sid.startswith(("has_", "is_")):
        return "condition"
    if sid.startswith(("may_", "must_", "can_")):
        return "action"
    return "action"


def _learn_vocab_from_answers(
    answers: dict,
    *,
    ontology_path: Path | None = None,
    dry_run: bool = False,
) -> dict:
    """Lazy-update policy_vocab.json from this run's CAR labels + resolved ids.

    Policy (safe, monotonic):
      • Never delete concepts or labels.
      • If symbol_id already exists → append any new English labels seen.
      • If symbol_id is novel → create a concept with role inferred from prefix
        (has_/is_ → condition, may_/must_ → action).
      • Skip empty labels.

    Returns report: path, added_labels count, new_concepts, details.
    """
    path = _resolve_vocab_write_path(ontology_path)
    ontology = _load_vocab_ontology(path if path.is_file() else None)
    if ontology_path is not None and path.is_file():
        ontology = _load_vocab_ontology(path)
    concepts = dict(ontology.get("concepts") or {})
    ontology.setdefault(
        "keyword_buckets",
        ontology.get("keyword_buckets")
        or {"condition": {}, "action": {}},
    )

    added_labels: list = []
    new_concepts: list = []

    def _ingest(label: str, sid: str, role_hint: str | None) -> None:
        lab = re.sub(r"\s+", " ", (label or "").strip())
        if not lab or not sid:
            return
        lab_key = lab.lower()
        role = role_hint or _role_from_symbol_id(sid)
        if sid not in concepts:
            concepts[sid] = {
                "role": role,
                "display": (lab[:1].upper() + lab[1:]) if lab else sid,
                "labels": [lab_key],
                "learned": True,
            }
            new_concepts.append(sid)
            added_labels.append((sid, lab_key))
            return
        meta = concepts[sid]
        labels = [str(x).lower() for x in (meta.get("labels") or [])]
        if lab_key not in labels and lab_key != sid.lower():
            labels.append(lab_key)
            meta["labels"] = labels
            if not meta.get("role"):
                meta["role"] = role
            added_labels.append((sid, lab_key))
            concepts[sid] = meta

    for _jid, ans in answers.items():
        if not isinstance(ans, dict):
            continue
        c = ans.get("condition")
        if isinstance(c, dict):
            _ingest(c.get("label") or "", c.get("symbol_id") or "", "condition")
        a = ans.get("action")
        if isinstance(a, dict):
            _ingest(a.get("label") or "", a.get("symbol_id") or "", "action")

    ontology["concepts"] = concepts
    ontology.setdefault("version", ontology.get("version") or "0.1")
    ontology.setdefault(
        "description",
        ontology.get("description")
        or "Lexicon grown from preprocess CAR runs (--vocab-learn).",
    )

    report = {
        "path": str(path),
        "added_labels": len(added_labels),
        "new_concepts": len(new_concepts),
        "details_labels": added_labels,
        "details_concepts": new_concepts,
        "dry_run": dry_run,
    }
    if dry_run or (not added_labels and not new_concepts):
        return report

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(ontology, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    state._VOCAB_CACHE = None
    return report
