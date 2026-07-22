from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from app.evaluation.corpus import (
    CorpusCaseKind,
    CorpusIntegrityError,
    CorpusReplayProvider,
    CorpusStore,
    SyntheticCorpusConfig,
    generate_corpus,
    validate_output_expectation,
)
from app.llm.provider import ProviderCallError
from app.llm.services import ClaimTranslationService
from app.verifier.ensemble import verify_translation_batch_ensemble
from app.verifier.verification import verify_claim


@pytest.fixture()
def micro_corpus(tmp_path: Path) -> CorpusStore:
    destination = tmp_path / "corpus"
    generate_corpus(
        destination,
        config=SyntheticCorpusConfig(
            seed=17,
            shard_size=17,
            single_per_finding_per_domain=2,
            multi_per_domain=2,
            ambiguous_per_domain=2,
            unsupported_per_domain=2,
            adversarial_per_domain=6,
        ),
    )
    return CorpusStore(destination)


def test_micro_corpus_is_deterministic_and_integrity_checked(tmp_path: Path) -> None:
    config = SyntheticCorpusConfig(
        seed=23,
        shard_size=19,
        single_per_finding_per_domain=2,
        multi_per_domain=1,
        ambiguous_per_domain=2,
        unsupported_per_domain=1,
        adversarial_per_domain=6,
    )
    first = tmp_path / "first"
    second = tmp_path / "second"
    manifest_a = generate_corpus(first, config=config)
    manifest_b = generate_corpus(second, config=config)
    assert manifest_a.model_dump(mode="json") == manifest_b.model_dump(mode="json")
    assert (
        hashlib.sha256((first / "manifest.json").read_bytes()).hexdigest()
        == hashlib.sha256((second / "manifest.json").read_bytes()).hexdigest()
    )
    CorpusStore(first).verify_integrity()


def test_integrity_verifier_detects_tampering(micro_corpus: CorpusStore) -> None:
    shard = next(item for item in micro_corpus.manifest.shards if item.record_type == "queries")
    path = micro_corpus.root / shard.relative_path
    path.write_text(path.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")
    with pytest.raises(CorpusIntegrityError, match="byte count mismatch|sha256 mismatch"):
        micro_corpus.verify_integrity(validate_records=False)


def test_every_micro_output_matches_its_intake_expectation(micro_corpus: CorpusStore) -> None:
    for output in micro_corpus.iter_outputs():
        case = micro_corpus.get_case(output.case_id)
        module = micro_corpus.get_policy(case.domain_id)
        validate_output_expectation(output, module)


def test_clean_cases_replay_through_full_ensemble(micro_corpus: CorpusStore) -> None:
    clean = [
        case
        for case in micro_corpus.iter_cases()
        if case.kind in {CorpusCaseKind.CLEAN_SINGLE, CorpusCaseKind.CLEAN_MULTI}
    ]
    # Exercise every domain and both clean shapes without making the unit test
    # suite solve every generated variation.
    selected = []
    seen: set[tuple[str, CorpusCaseKind, tuple[str, ...]]] = set()
    for case in clean:
        key = (case.domain_id, case.kind, tuple(item.value for item in case.expected_findings))
        if key not in seen:
            seen.add(key)
            selected.append(case)
    for case in selected:
        module = micro_corpus.get_policy(case.domain_id)
        outputs = [item.as_raw_output() for item in micro_corpus.outputs_for_case(case.case_id)]
        result = verify_translation_batch_ensemble(
            module,
            outputs,
            required_agreement=case.required_agreement,
        )
        assert result.status == case.expected_alignment_status
        if case.expected_alignment_status.value == "ALIGNED":
            assert sorted(item.finding.value for item in result.groups) == sorted(
                item.value for item in case.expected_findings
            )
        else:
            # Impossible premises are intentionally excluded by the non-vacuous
            # translation-agreement gate. The direct verifier must still classify
            # the typed gold claim correctly.
            assert [verify_claim(module, claim).finding for claim in case.gold_claims] == list(
                case.expected_findings
            )


def test_ambiguous_unsupported_and_adversarial_cases_abstain(micro_corpus: CorpusStore) -> None:
    selected: dict[CorpusCaseKind, object] = {}
    for case in micro_corpus.iter_cases():
        selected.setdefault(case.kind, case)
    for kind in (
        CorpusCaseKind.SEMANTIC_DISAGREEMENT,
        CorpusCaseKind.DECLARED_AMBIGUITY,
        CorpusCaseKind.UNSUPPORTED,
        CorpusCaseKind.ADVERSARIAL,
    ):
        case = selected[kind]
        module = micro_corpus.get_policy(case.domain_id)
        result = verify_translation_batch_ensemble(
            module,
            [item.as_raw_output() for item in micro_corpus.outputs_for_case(case.case_id)],
            required_agreement=case.required_agreement,
        )
        assert result.status == case.expected_alignment_status


def test_corpus_replay_provider_drives_translation_service(micro_corpus: CorpusStore) -> None:
    case = next(
        item for item in micro_corpus.iter_cases() if item.kind == CorpusCaseKind.CLEAN_SINGLE
    )
    module = micro_corpus.get_policy(case.domain_id)
    provider = CorpusReplayProvider(micro_corpus, case_id=case.case_id)
    service = ClaimTranslationService(provider)
    result = service.translate(
        text=case.query_text,
        module=module,
        translator_id="translator_a",
    )
    assert result.provider == "local-corpus"
    assert result.metadata["case_id"] == case.case_id
    assert result.parsed.policy_semantic_hash == case.policy_semantic_hash


def test_replay_provider_preserves_intentionally_invalid_mock(micro_corpus: CorpusStore) -> None:
    case = next(
        item
        for item in micro_corpus.iter_cases()
        if item.kind == CorpusCaseKind.ADVERSARIAL
        and micro_corpus.get_output(item.case_id, "translator_a").variant.value
        in {"MALFORMED_JSON", "EXTRA_FIELD", "DUPLICATE_CLAIM_ID"}
    )
    provider = CorpusReplayProvider(micro_corpus, case_id=case.case_id)
    service = ClaimTranslationService(provider)
    with pytest.raises(ProviderCallError, match="intentionally not parseable"):
        service.translate(
            text=case.query_text,
            module=micro_corpus.get_policy(case.domain_id),
            translator_id="translator_a",
        )


def test_stratified_corpus_regression_runner(micro_corpus: CorpusStore) -> None:
    from app.evaluation.corpus_runner import run_corpus_regression

    report = run_corpus_regression(micro_corpus.root, limit=30)
    assert report.passed, report.model_dump_json(indent=2)
    assert report.selected_cases == 30
    assert report.checked_outputs == 90
    assert report.checked_gold_claims > 0
