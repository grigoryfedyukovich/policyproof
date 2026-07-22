from __future__ import annotations

from pathlib import Path

from app.evaluation.corpus import CorpusCaseKind, CorpusStore, IntakeExpectation

CORPUS_ROOT = Path(__file__).parents[1] / "evals" / "corpus" / "v0.1"


def test_packaged_corpus_has_thousands_of_queries_and_outputs() -> None:
    store = CorpusStore(CORPUS_ROOT)
    manifest = store.manifest
    assert manifest.policy_count == 6
    assert manifest.query_count == 6_000
    assert manifest.output_count == 18_000
    assert manifest.translator_count == 3
    assert set(manifest.counts_by_domain.values()) == {1_000}
    assert manifest.counts_by_case_kind == {
        "ADVERSARIAL": 450,
        "CLEAN_MULTI": 900,
        "CLEAN_SINGLE": 3_600,
        "DECLARED_AMBIGUITY": 300,
        "SEMANTIC_DISAGREEMENT": 300,
        "UNSUPPORTED": 450,
    }
    assert manifest.counts_by_expected_finding == {
        "IMPOSSIBLE_PREMISES": 900,
        "INVALID": 1_800,
        "SATISFIABLE_BUT_NOT_ENTAILED": 900,
        "VALID": 1_800,
    }


def test_packaged_corpus_shards_and_foreign_keys_are_valid() -> None:
    store = CorpusStore(CORPUS_ROOT)
    # Hash every packaged artifact and validate all cross-record relationships.
    # Record schema validation is covered by generator tests and would duplicate
    # tens of thousands of Pydantic parses on every test run.
    store.verify_integrity(validate_records=False)
    cases = list(store.iter_cases())
    outputs = list(store.iter_outputs())
    assert len(cases) == store.manifest.query_count
    assert len(outputs) == store.manifest.output_count
    assert len({item.case_id for item in cases}) == len(cases)
    assert len({item.output_id for item in outputs}) == len(outputs)
    assert {item.case_id for item in outputs} == {item.case_id for item in cases}


def test_packaged_corpus_contains_positive_negative_and_boundary_mocks() -> None:
    store = CorpusStore(CORPUS_ROOT)
    cases = list(store.iter_cases())
    outputs = list(store.iter_outputs())
    assert {item.kind for item in cases} == set(CorpusCaseKind)
    assert {item.expected_intake for item in outputs} == set(IntakeExpectation)
    assert any("prompt-pressure" in item.tags for item in cases)
    assert any("partial-intake-failure" in item.tags for item in cases)
    assert any("clause-splitting" in item.tags for item in cases)
