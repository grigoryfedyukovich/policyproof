from __future__ import annotations

import time
from collections import defaultdict
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.compiler.z3_compiler import CompiledPolicy, compile_policy
from app.evaluation.corpus import CorpusCase, CorpusStore, validate_output_expectation
from app.verifier.ensemble import verify_translation_batch_ensemble
from app.verifier.verification import verify_claim


class CorpusRegressionFailure(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    case_id: str
    stage: str
    expected: str
    actual: str


class CorpusRegressionReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    corpus_version: str
    selected_cases: int = Field(ge=0)
    checked_outputs: int = Field(ge=0)
    checked_gold_claims: int = Field(ge=0)
    passed: bool
    elapsed_ms: float = Field(ge=0)
    failures: tuple[CorpusRegressionFailure, ...] = ()


def stratified_cases(store: CorpusStore, *, limit: int | None) -> list[CorpusCase]:
    cases = list(store.iter_cases())
    if limit is None or limit <= 0 or limit >= len(cases):
        return cases
    groups: dict[tuple[str, str], list[CorpusCase]] = defaultdict(list)
    for case in cases:
        groups[(case.domain_id, case.kind.value)].append(case)
    ordered_groups = [groups[key] for key in sorted(groups)]
    selected: list[CorpusCase] = []
    offset = 0
    while len(selected) < limit:
        advanced = False
        for group in ordered_groups:
            if offset < len(group):
                selected.append(group[offset])
                advanced = True
                if len(selected) == limit:
                    break
        if not advanced:
            break
        offset += 1
    return selected


def run_corpus_regression(
    corpus_root: str | Path,
    *,
    limit: int | None = 120,
    timeout_ms: int = 2_000,
) -> CorpusRegressionReport:
    started = time.perf_counter()
    store = CorpusStore(corpus_root)
    store.verify_integrity(validate_records=False)
    failures: list[CorpusRegressionFailure] = []
    output_count = 0
    gold_count = 0
    selected = stratified_cases(store, limit=limit)
    compiled_by_domain: dict[str, CompiledPolicy] = {}
    for case in selected:
        module = store.get_policy(case.domain_id)
        compiled = compiled_by_domain.get(case.domain_id)
        if compiled is None:
            compiled = compile_policy(module)
            compiled_by_domain[case.domain_id] = compiled
        outputs = store.outputs_for_case(case.case_id)
        for output in outputs:
            output_count += 1
            try:
                validate_output_expectation(output, module)
            except ValueError as error:
                failures.append(
                    CorpusRegressionFailure(
                        case_id=case.case_id,
                        stage=f"intake:{output.translator_id}",
                        expected=output.expected_intake.value,
                        actual=str(error),
                    )
                )
        ensemble = verify_translation_batch_ensemble(
            module,
            [output.as_raw_output() for output in outputs],
            required_agreement=case.required_agreement,
            timeout_ms=timeout_ms,
            compiled=compiled,
        )
        if ensemble.status != case.expected_alignment_status:
            failures.append(
                CorpusRegressionFailure(
                    case_id=case.case_id,
                    stage="alignment",
                    expected=case.expected_alignment_status.value,
                    actual=ensemble.status.value,
                )
            )
        for claim, expected in zip(case.gold_claims, case.expected_findings, strict=True):
            gold_count += 1
            actual = verify_claim(module, claim, timeout_ms=timeout_ms, compiled=compiled).finding
            if actual != expected:
                failures.append(
                    CorpusRegressionFailure(
                        case_id=case.case_id,
                        stage=f"gold-claim:{claim.claim_id}",
                        expected=expected.value,
                        actual=actual.value,
                    )
                )
    elapsed_ms = (time.perf_counter() - started) * 1_000
    return CorpusRegressionReport(
        corpus_version=store.manifest.corpus_version,
        selected_cases=len(selected),
        checked_outputs=output_count,
        checked_gold_claims=gold_count,
        passed=not failures,
        elapsed_ms=round(elapsed_ms, 3),
        failures=tuple(failures),
    )
