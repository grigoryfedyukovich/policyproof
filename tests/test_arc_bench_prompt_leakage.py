"""Automated benchmark-leakage guard for every live prompt string.

Why this file exists
--------------------
Prompt text is the one place corpus content can leak into a run without
anyone noticing: it is sent to the model on every single item, it does not
show up as a "wrong answer" in any score, and it is easy to introduce
accidentally -- the natural way to fix a prompt-calibration bug is to look
at the traces that exposed it and paste the offending phrasing straight
into the prompt as an illustration. That is exactly how several real leaks
got in:

  * verbatim GOV.UK CBT/moped source text, quoted twice, in the Phase 1
    atom prompt -- text that appears in several evaluated items' own
    source documents;
  * "Everyone who has parental responsibility for the child", plus the
    whole parental-responsibility / directors / joint-tenant running
    example cluster, in the policy-unit prompt;
  * "you meet the conditions for registering" -- verbatim electoral-
    registration document text;
  * three of four condition/action modality examples ("you will not be
    paid", "you can claim expenses", "you cannot get consent") -- verbatim
    across eleven distinct items;
  * question-side qualifying-phrase examples lifted from the real
    questions that motivated the fix.

Every one of those was in-sample: the phrasing came from documents
belonging to items in the evaluated set.

Two layers here
---------------
1. ``test_no_known_corpus_phrases_in_any_live_prompt`` -- a denylist of
   distinctive phrases confirmed to come from real corpus documents. Cheap,
   runs anywhere, no corpus needed. Add to it whenever a new leak is found.

2. ``test_no_ngram_overlap_with_corpus`` -- the real check: n-gram overlap
   of every live prompt against actual corpus documents/questions/scenarios.
   Skips when no corpus is available, so this file stays runnable in CI
   without shipping benchmark data.

On thresholds: 4-gram is the right floor. An earlier audit at 5-gram missed
two genuine verbatim lifts ("you can claim expenses", "you cannot get
consent") purely because they are four words long. Below 4, generic English
collides constantly and the signal disappears.

Known-benign 4-gram collisions are listed in ``_GENERIC_ALLOWED`` with the
reason each is generic instructional/schema phrasing rather than lifted
content, so the expected overlap count is zero and any new hit is a real
signal rather than noise to be squinted at.
"""

from __future__ import annotations

from _arc_source import arc_bench_source
import importlib.util
import os
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


@pytest.fixture(scope="module")
def arc():
    spec = importlib.util.spec_from_file_location(
        "arc_bench", _REPO_ROOT / "bench" / "arc_bench.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def live_prompts(arc) -> dict[str, str]:
    """Every benchmark/production prompt string that can reach a model."""
    from app.llm import services

    return {
        "build_question_prompt": arc.build_question_prompt(),
        "build_question_prompt(has_groups=False)": arc.build_question_prompt(has_groups=False),
        "build_question_atom_prompt": arc.build_question_atom_prompt(),
        "build_premise_prompt": arc.build_premise_prompt(),
        "build_premise_atom_prompt": arc.build_premise_atom_prompt(),
        "build_policy_unit_prompt": arc.build_policy_unit_prompt(),
        "build_atom_prompt": arc.build_atom_prompt(),
        "build_phase2_repair_prompt(premise)": arc.build_phase2_repair_prompt(kind="premise"),
        "build_phase2_repair_prompt(question)": arc.build_phase2_repair_prompt(kind="question"),
        "build_atom_list_repair_prompt": arc.build_atom_list_repair_prompt(),
        "build_refine_car_prompt": arc.build_refine_car_prompt(),
        "build_core_check_prompt": arc.build_core_check_prompt(),
        "services.CLAIM_TRANSLATOR_PROMPT": services.CLAIM_TRANSLATOR_PROMPT,
        "services.POLICY_UNIT_PROMPT": services.POLICY_UNIT_PROMPT,
        "services.ATOM_PROMPT": services.ATOM_PROMPT,
        "services.CAR_LIST_PROMPT": services.CAR_LIST_PROMPT,
        "services.CAR_LIST_REPAIR_PROMPT": services.CAR_LIST_REPAIR_PROMPT,
        "services.ANSWER_REVISION_PROMPT": services.ANSWER_REVISION_PROMPT,
    }


# Distinctive phrases confirmed present in real corpus source documents or
# questions. Each was a live leak at some point; keep them listed so a
# revert or a copy-paste from an old revision fails loudly.
_KNOWN_CORPUS_PHRASES = (
    # GOV.UK CBT / moped training document
    "ride safely",
    "practise for your full test",
    "moped",
    "take CBT",
    # adoption / parental-responsibility guidance
    "parental responsibility",
    # electoral registration guidance
    "meet the conditions for registering",
    # condition/action modality examples lifted verbatim
    "you will not be paid",
    "you can claim expenses",
    "you cannot get consent",
    # tenancy / company guidance
    "joint tenant",
    "all directors",
    # real question text used as qualifying-phrase examples
    "for the period we were dormant",
    "for five years",
    "if I apply online",
)


def test_no_known_corpus_phrases_in_any_live_prompt(live_prompts) -> None:
    offenders: list[str] = []
    for name, prompt in live_prompts.items():
        low = prompt.lower()
        for phrase in _KNOWN_CORPUS_PHRASES:
            if phrase.lower() in low:
                offenders.append(f"{name}: {phrase!r}")
    assert not offenders, (
        "Benchmark-derived text found in live prompt(s) -- this is sent to the "
        "model on every item and is in-sample leakage:\n  "
        + "\n  ".join(offenders)
        + "\n\nReplace with synthetic wording in an unrelated invented domain. "
        "Citing the real example in a DOCSTRING or COMMENT is fine (never sent "
        "to the model); only the returned prompt string is restricted."
    )


def test_no_known_corpus_phrases_in_runtime_source() -> None:
    """Production source itself stays benchmark-agnostic, not just prompts.

    This is stricter than the payload firewall: comments/docstrings are not sent
    to the model, but keeping corpus-derived examples out of runtime source avoids
    accidental future promotion into a prompt and makes contamination auditable.
    """
    offenders: list[str] = []
    for path in (
        _REPO_ROOT / "bench" / "arc_bench.py",
        _REPO_ROOT / "backend" / "app" / "llm" / "services.py",
    ):
        text = (arc_bench_source(path) if path.name == "arc_bench.py"
                else path.read_text(encoding="utf-8"))
        low = text.lower()
        for phrase in _KNOWN_CORPUS_PHRASES:
            if phrase.lower() in low:
                offenders.append(f"{path.relative_to(_REPO_ROOT)}: {phrase!r}")
    assert not offenders, (
        "Benchmark-derived text found in runtime source:\n  "
        + "\n  ".join(offenders)
    )


# Generic instructional/schema phrasing that collides with corpus text by
# chance rather than by derivation. Each is the prompt's own voice.
_GENERIC_ALLOWED = {
    "if you are not",        # "...so if you are not sure, OMIT the key"
    "must be one of",        # "...must be one of that GroupDecl's declared attributes"
    "is not an explicit",    # "...or plausible inference is not an explicit fact."
    "not an explicit fact",  # same sentence
}


def _ngrams(text: str, n: int) -> set[str]:
    words = re.findall(r"[a-z']+", text.lower())
    return {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}


def _load_corpus_text() -> list[str]:
    """Corpus text from a trace directory, if one is available.

    Point ARC_BENCH_LEAK_CORPUS at a directory of run traces (or drop them
    in tests/leak_corpus/) to enable the n-gram check. Only source-document
    text, questions and scenarios are collected -- NOT model output, which
    echoes prompt wording back into the trace and produces false positives
    (confirmed: 'is not an explicit fact' matched only because the model
    repeated the prompt's own sentence in an unsupported_fragments reason).
    """
    candidates = []
    env = os.environ.get("ARC_BENCH_LEAK_CORPUS")
    if env:
        candidates.append(Path(env))
    candidates.append(Path(__file__).parent / "leak_corpus")

    chunks: list[str] = []
    for root in candidates:
        if not root.is_dir():
            continue
        for path in root.rglob("*.txt"):
            content = path.read_text(errors="ignore")
            for match in re.finditer(r'"text": "(.{400,}?)"\}', content):
                chunks.append(match.group(1))
            for pattern in (r"QUESTION\n(.*?)\n\n", r"SCENARIO\n(.*?)\n\n"):
                found = re.search(pattern, content, re.S)
                if found:
                    chunks.append(found.group(1))
        if chunks:
            break
    return chunks


def test_no_ngram_overlap_with_corpus(live_prompts) -> None:
    chunks = _load_corpus_text()
    if not chunks:
        pytest.skip(
            "no leak corpus available -- set ARC_BENCH_LEAK_CORPUS to a trace "
            "directory, or add traces under tests/leak_corpus/, to enable this check"
        )
    corpus_4grams = _ngrams(" ".join(chunks), 4)
    offenders: list[str] = []
    for name, prompt in live_prompts.items():
        for hit in sorted(_ngrams(prompt, 4) & corpus_4grams):
            if hit not in _GENERIC_ALLOWED:
                offenders.append(f"{name}: {hit!r}")
    assert not offenders, (
        "Live prompt(s) share 4-grams with real corpus documents/questions:\n  "
        + "\n  ".join(offenders)
        + "\n\nIf genuinely generic instructional phrasing, add it to "
        "_GENERIC_ALLOWED with a justification. Otherwise replace with "
        "synthetic wording."
    )
