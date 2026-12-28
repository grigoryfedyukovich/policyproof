"""Shared inference rules for Cedar transfer and archived PolicyProof replay."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from . import r7_transfer as native
from . import r83e_design as questions
from .r8_synthesis import MAX_COMBINATIONS, narrative_prediction
from .study import digest


@dataclass(frozen=True)
class Protocol:
    version: str = "r84-transfer-v1"
    families: int = 32
    development_profiles: int = 16
    narratives_per_family: int = 6
    candidate_limit: int = MAX_COMBINATIONS
    question_budget: int = 2
    bootstrap_repetitions: int = 10_000
    seed: str = "policyproof-r84-transfer-v1"

    def record(self):
        return {
            **asdict(self),
            "native": native.SETTINGS,
            "initial_clause_attempts_per_paragraph": 1,
            "targeted_sentence_retries": 1,
            "diagnostic_after_invalid_targeted_retry": 1,
            "whole_attempts": 1,
            "whole_invalid_diagnostic_retries": 1,
            "specialist_attempts_on_singleton": 2,
            "ordinary_control_attempts_on_singleton": 2,
            "mapping_failure_retries": 1,
            "direct_failure_retries": 1,
            "response_retries_for": ["abstain", "timeout"],
            "compiler_admission": "typed source-linked clauses; exact unique excerpts for "
            "authorship additions and mapping retries; unassigned facts remain unknown",
            "ranking": "original clause preference order, deterministic finite-vector grouping; "
            "retain an executable incumbent over identical or indistinguishable candidates",
            "fallback": "use whole policy only when initial recovered clause composition is empty; "
            "retain that incumbent if later source completion adds a policy",
            "reader_failure": "an unusable or inconsistent path returns the original incumbent",
            "reader_budget": "at most two random distinguishing questions on permitted rows",
            "independence": "author roles use separate fresh sessions; source-identical reader "
            "packets share one sampled verdict across method arms",
        }


CONFIG = Protocol()
FAILURES = frozenset({"timeout", "abstain"})


def source_seed(source):
    return f"{CONFIG.seed}/{digest(source.encode())}"


def pool(vectors, incumbent):
    """Preserve admission order while making an executable incumbent available."""
    return list(dict.fromkeys([*vectors, *([incumbent] if incumbent is not None else [])]))


def plan(vectors, permitted, seed):
    if not vectors:
        return {}
    return questions.random_tree(vectors, permitted, seed, budget=CONFIG.question_budget)


def choose(tree, vectors, incumbent, reader):
    if not vectors:
        if incumbent is not None:
            raise ValueError("incumbent outside an empty policy pool")
        return {"vector": None, "status": "unanswered", "observations": []}
    if incumbent not in vectors:
        raise ValueError("incumbent missing from policy pool")
    return questions.replay(tree, vectors, incumbent, reader)


def policy_answer(vector, mapping, domain):
    return narrative_prediction([vector] if vector is not None else [], mapping, domain)


def retry_result(original, retry):
    if retry is not None and original["status"] not in FAILURES:
        raise ValueError("retry would overwrite an originally accepted or ineligible result")
    return original if retry is None else retry
