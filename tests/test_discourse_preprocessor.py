from __future__ import annotations

import sys
from pathlib import Path

from app.policy_builder.discourse import process_text, trees_to_llm_jobs

_BENCH_DIR = Path(__file__).resolve().parents[1] / "bench"


def test_process_text_splits_sentences() -> None:
    text = "You must be over 18. You must also be a resident."
    trees = process_text(text)
    assert len(trees) == 2


def test_plain_if_sentence_splits_into_antecedent_and_consequent_jobs() -> None:
    text = "If you cannot get consent, you can ask the court to decide."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    roles = {job["role"] for job in jobs}
    assert "antecedent" in roles
    assert "consequent" in roles


def test_jobs_carry_stable_ids_for_answer_lookup() -> None:
    text = "If you cannot get consent, you can ask the court to decide."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    ids = [job["id"] for job in jobs]
    assert len(ids) == len(set(ids))  # every job id is unique
    assert all(job_id.startswith("s0_") for job_id in ids)


def test_compat_shim_reexports_same_functions() -> None:
    """bench/nl2logic_preprocessor.py must keep working as a thin re-export
    of app.policy_builder.discourse — this is what bench's own import path
    (_import_preprocessor in arc_bench.py) falls back to.
    """
    if str(_BENCH_DIR) not in sys.path:
        sys.path.insert(0, str(_BENCH_DIR))
    import nl2logic_preprocessor as shim
    from app.policy_builder import discourse

    assert shim.process_text is discourse.process_text
    assert shim.trees_to_llm_jobs is discourse.trees_to_llm_jobs
    assert shim.reconstruct is discourse.reconstruct
    assert shim.Node is discourse.Node
