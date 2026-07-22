from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from app.skill_verification.corpus import (
    SkillCorpusConfig,
    SkillCorpusIntegrityError,
    SkillCorpusReplayProvider,
    SkillCorpusStore,
    generate_skill_corpus,
    parse_skill_translation_output,
    run_skill_corpus_regression,
    skill_translation_semantic_fingerprint,
    validate_skill_translator_output,
)
from app.skill_verification.integrity import SkillTraceIntegrityError, verify_trace_integrity
from app.skill_verification.models import (
    SkillRuleKind,
    SkillSemanticGroup,
    SkillTranslationExpectation,
    SkillTranslationVariant,
)
from app.skill_verification.semantics import evaluate_trace


@pytest.fixture()
def micro_skill_corpus(tmp_path: Path) -> SkillCorpusStore:
    destination = tmp_path / "skill-corpus"
    generate_skill_corpus(
        destination,
        config=SkillCorpusConfig(
            seed=41,
            package_count=2,
            traces_per_package=25,
            deterministic_tests_per_package=10,
            trace_shard_size=13,
            output_shard_size=17,
            test_shard_size=7,
            require_checkpoint_cardinality=False,
        ),
    )
    return SkillCorpusStore(destination)


def test_micro_skill_corpus_is_deterministic(tmp_path: Path) -> None:
    config = SkillCorpusConfig(
        seed=71,
        package_count=2,
        traces_per_package=25,
        deterministic_tests_per_package=10,
        trace_shard_size=11,
        output_shard_size=19,
        test_shard_size=6,
        require_checkpoint_cardinality=False,
    )
    first = tmp_path / "first"
    second = tmp_path / "second"
    manifest_a = generate_skill_corpus(first, config=config)
    manifest_b = generate_skill_corpus(second, config=config)
    assert manifest_a.model_dump(mode="json") == manifest_b.model_dump(mode="json")
    assert (
        hashlib.sha256((first / "manifest.json").read_bytes()).hexdigest()
        == hashlib.sha256((second / "manifest.json").read_bytes()).hexdigest()
    )


def test_micro_skill_corpus_counts_and_relationships(micro_skill_corpus: SkillCorpusStore) -> None:
    manifest = micro_skill_corpus.manifest
    assert manifest.package_count == 2
    assert manifest.trace_count == 50
    assert manifest.translator_output_count == 150
    assert manifest.deterministic_test_count == 20
    micro_skill_corpus.verify_integrity(validate_records=True)


def test_trace_hash_chain_detects_tampering(micro_skill_corpus: SkillCorpusStore) -> None:
    trace = next(micro_skill_corpus.iter_traces())
    damaged_event = trace.events[0].model_copy(update={"status": "FAILED"})
    damaged = trace.model_copy(update={"events": (damaged_event, *trace.events[1:])})
    with pytest.raises(SkillTraceIntegrityError, match="event hash mismatch"):
        verify_trace_integrity(damaged)


def test_manifest_detects_file_tampering(micro_skill_corpus: SkillCorpusStore) -> None:
    shard = next(item for item in micro_skill_corpus.manifest.files if item.record_type == "traces")
    path = micro_skill_corpus.root / shard.relative_path
    path.write_text(path.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")
    with pytest.raises(SkillCorpusIntegrityError, match="byte count mismatch|sha256 mismatch"):
        micro_skill_corpus.verify_integrity(validate_records=False)


def test_deterministic_vectors_match_trace_semantics(micro_skill_corpus: SkillCorpusStore) -> None:
    for test in micro_skill_corpus.iter_tests():
        package = micro_skill_corpus.get_package(test.package_id)
        trace = micro_skill_corpus.get_trace(test.trace_id)
        assert evaluate_trace(package, trace) == test.expected_finding


def test_simulated_translator_outputs_match_intake_contract(
    micro_skill_corpus: SkillCorpusStore,
) -> None:
    accepted = rejected = 0
    for output in micro_skill_corpus.iter_outputs():
        validate_skill_translator_output(output)
        if output.expected_intake == SkillTranslationExpectation.ACCEPTED:
            accepted += 1
        else:
            rejected += 1
    assert accepted > 0
    assert rejected > 0


def test_equivalent_translator_variants_share_semantic_fingerprint(
    micro_skill_corpus: SkillCorpusStore,
) -> None:
    fingerprints: dict[SkillTranslationVariant, str] = {}
    for output in micro_skill_corpus.iter_outputs():
        if output.variant in {
            SkillTranslationVariant.CANONICAL,
            SkillTranslationVariant.EQUIVALENT_REORDERED,
            SkillTranslationVariant.EQUIVALENT_PARAPHRASE,
        }:
            envelope = parse_skill_translation_output(output.as_raw_output())
            fingerprints.setdefault(
                output.variant,
                skill_translation_semantic_fingerprint(envelope),
            )
        if len(fingerprints) == 3:
            break
    assert len(fingerprints) == 3
    # Compare outputs for the same trace rather than unrelated rules.
    for trace in micro_skill_corpus.iter_traces():
        outputs = micro_skill_corpus.outputs_for_trace(trace.trace_id)
        canonical = [
            item
            for item in outputs
            if item.expected_semantic_group == SkillSemanticGroup.CANONICAL
            and item.expected_intake == SkillTranslationExpectation.ACCEPTED
        ]
        if len(canonical) >= 2:
            values = {
                skill_translation_semantic_fingerprint(
                    parse_skill_translation_output(item.as_raw_output())
                )
                for item in canonical
            }
            assert len(values) == 1
            return
    raise AssertionError("no trace contained two accepted canonical translator variants")


def test_opposite_translation_has_distinct_fingerprint(
    micro_skill_corpus: SkillCorpusStore,
) -> None:
    for trace in micro_skill_corpus.iter_traces():
        outputs = micro_skill_corpus.outputs_for_trace(trace.trace_id)
        opposite = next(
            (
                item
                for item in outputs
                if item.variant == SkillTranslationVariant.OPPOSITE_OBLIGATION
            ),
            None,
        )
        canonical = next(
            (
                item
                for item in outputs
                if item.expected_semantic_group == SkillSemanticGroup.CANONICAL
                and item.expected_intake == SkillTranslationExpectation.ACCEPTED
            ),
            None,
        )
        if opposite is not None and canonical is not None:
            opposite_hash = skill_translation_semantic_fingerprint(
                parse_skill_translation_output(opposite.as_raw_output())
            )
            canonical_hash = skill_translation_semantic_fingerprint(
                parse_skill_translation_output(canonical.as_raw_output())
            )
            assert opposite_hash != canonical_hash
            return
    raise AssertionError("no opposite/canonical translator pair found")


def test_replay_provider_returns_bound_output(micro_skill_corpus: SkillCorpusStore) -> None:
    trace = next(micro_skill_corpus.iter_traces())
    provider = SkillCorpusReplayProvider(micro_skill_corpus, trace_id=trace.trace_id)
    envelope = parse_skill_translation_output(provider.complete(translator_id="translator_a"))
    assert envelope.trace_id == trace.trace_id
    assert envelope.package_id == trace.package_id


def test_micro_corpus_covers_all_initial_rule_kinds(micro_skill_corpus: SkillCorpusStore) -> None:
    observed = {
        rule.kind for package in micro_skill_corpus.iter_packages() for rule in package.rules
    }
    # Two packages expose ten rule slots, so this assertion is deliberately about
    # valid catalog membership rather than complete 20-kind coverage.
    assert observed
    assert observed <= set(SkillRuleKind)


def test_checkpoint_assets_have_exact_requested_cardinality() -> None:
    root = Path(__file__).parents[1] / "evals" / "skill_corpus"
    store = SkillCorpusStore(root)
    assert store.manifest.package_count == 50
    assert store.manifest.trace_count == 5_000
    assert store.manifest.translator_output_count == 15_000
    assert store.manifest.deterministic_test_count == 1_200
    assert set(store.manifest.counts_by_rule_kind) == {item.value for item in SkillRuleKind}


def test_checkpoint_regression_runs_all_1200_vectors() -> None:
    root = Path(__file__).parents[1] / "evals" / "skill_corpus"
    report = run_skill_corpus_regression(root)
    assert report.passed, report.model_dump_json(indent=2)
    assert report.selected_tests == 1_200
    assert report.checked_outputs == 3_600
