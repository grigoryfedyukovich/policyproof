from __future__ import annotations

import hashlib
import json
import random
import re
import shutil
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.evaluation.corpus import CorpusCase, CorpusCaseKind, CorpusStore
from app.verifier.alignment import AlignmentStatus
from app.verifier.models import Finding

BENCHMARK_PACKAGE_VERSION = "0.1"
BENCHMARK_GENERATOR_VERSION = "policyproof-0.8.0"
DEFAULT_BENCHMARK_SEED = 20_260_719


class BenchmarkIntegrityError(ValueError):
    pass


class BenchmarkSplit(StrEnum):
    DEVELOPMENT = "DEVELOPMENT"
    VALIDATION = "VALIDATION"
    TEST = "TEST"


class AnnotationDisposition(StrEnum):
    ACCEPT = "ACCEPT"
    NEEDS_ADJUDICATION = "NEEDS_ADJUDICATION"
    EXCLUDE = "EXCLUDE"


class AnnotationConfidence(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BenchmarkCaseRef(FrozenModel):
    case_id: str
    source_case_id: str
    domain_id: str
    split: BenchmarkSplit
    query_sha256: str
    policy_semantic_hash: str
    expected_alignment_status: AlignmentStatus
    gold_claim_count: int = Field(ge=0)
    tags: tuple[str, ...] = ()
    naturalistic: bool = False
    source_origin: str = "synthetic-corpus"
    license_id: str = "INTERNAL-TEST-FIXTURE"


class CaseAnnotation(FrozenModel):
    annotation_id: str
    case_id: str
    annotator_id: str
    disposition: AnnotationDisposition
    expected_alignment_status: AlignmentStatus | None = None
    expected_findings: tuple[Finding, ...] = ()
    confidence: AnnotationConfidence
    rationale: str = Field(min_length=1, max_length=10_000)
    evidence_notes: tuple[str, ...] = ()
    created_at: str
    fixture_annotation: bool = False

    @model_validator(mode="after")
    def validate_label(self) -> CaseAnnotation:
        if self.disposition == AnnotationDisposition.ACCEPT:
            if self.expected_alignment_status is None:
                raise ValueError("accepted annotation requires an alignment status")
        elif self.expected_findings:
            raise ValueError("non-accepted annotations cannot carry expected findings")
        return self

    def label_fingerprint(self) -> str | None:
        if self.disposition != AnnotationDisposition.ACCEPT:
            return None
        payload = {
            "alignment": self.expected_alignment_status.value
            if self.expected_alignment_status is not None
            else None,
            "findings": sorted(item.value for item in self.expected_findings),
        }
        return _sha256_json(payload)


class CaseAdjudication(FrozenModel):
    adjudication_id: str
    case_id: str
    adjudicator_id: str
    disposition: AnnotationDisposition
    expected_alignment_status: AlignmentStatus | None = None
    expected_findings: tuple[Finding, ...] = ()
    rationale: str = Field(min_length=1, max_length=10_000)
    resolved_annotation_ids: tuple[str, ...] = Field(min_length=2)
    created_at: str

    @model_validator(mode="after")
    def validate_label(self) -> CaseAdjudication:
        if self.disposition == AnnotationDisposition.ACCEPT:
            if self.expected_alignment_status is None:
                raise ValueError("accepted adjudication requires an alignment status")
        elif self.expected_findings:
            raise ValueError("non-accepted adjudications cannot carry expected findings")
        return self


class ResolvedBenchmarkLabel(FrozenModel):
    case_id: str
    disposition: AnnotationDisposition
    expected_alignment_status: AlignmentStatus | None = None
    expected_findings: tuple[Finding, ...] = ()
    resolution: str
    supporting_annotation_ids: tuple[str, ...]
    fixture_only: bool


class BenchmarkFile(FrozenModel):
    relative_path: str
    record_type: str
    record_count: int = Field(ge=0)
    byte_count: int = Field(ge=0)
    sha256: str


class BenchmarkPackageManifest(FrozenModel):
    package_version: str = BENCHMARK_PACKAGE_VERSION
    generator_version: str = BENCHMARK_GENERATOR_VERSION
    seed: int
    source_corpus_manifest_sha256: str
    case_count: int = Field(ge=0)
    annotation_count: int = Field(ge=0)
    adjudication_count: int = Field(ge=0)
    required_annotations_per_case: int = Field(default=2, ge=2, le=10)
    counts_by_split: dict[str, int]
    counts_by_domain: dict[str, int]
    counts_by_expected_finding: dict[str, int]
    fixture_annotation_count: int = Field(ge=0)
    independently_human_adjudicated: bool = False
    files: tuple[BenchmarkFile, ...]
    content_sha256: str


class LeakagePair(FrozenModel):
    left_case_id: str
    right_case_id: str
    left_split: BenchmarkSplit
    right_split: BenchmarkSplit
    similarity: float = Field(ge=0, le=1)
    exact: bool


class LeakageReport(FrozenModel):
    case_count: int = Field(ge=0)
    exact_cross_split_duplicates: int = Field(ge=0)
    near_cross_split_duplicates: int = Field(ge=0)
    threshold: float = Field(ge=0, le=1)
    pairs: tuple[LeakagePair, ...]
    passed: bool


class BenchmarkValidationReport(FrozenModel):
    package_version: str
    case_count: int
    resolved_case_count: int
    excluded_case_count: int
    unresolved_case_count: int
    fixture_only_case_count: int
    integrity_valid: bool
    source_binding_valid: bool
    leakage: LeakageReport
    warnings: tuple[str, ...]


_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_json(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    return _sha256_bytes(encoded)


def _canonical_manifest_payload(manifest: BenchmarkPackageManifest) -> dict[str, Any]:
    return manifest.model_dump(mode="json", exclude={"content_sha256"})


def create_benchmark_manifest(
    *,
    seed: int,
    source_corpus_manifest_sha256: str,
    case_count: int,
    annotation_count: int,
    adjudication_count: int,
    required_annotations_per_case: int,
    counts_by_split: dict[str, int],
    counts_by_domain: dict[str, int],
    counts_by_expected_finding: dict[str, int],
    fixture_annotation_count: int,
    independently_human_adjudicated: bool,
    files: tuple[BenchmarkFile, ...],
    package_version: str = BENCHMARK_PACKAGE_VERSION,
    generator_version: str = BENCHMARK_GENERATOR_VERSION,
) -> BenchmarkPackageManifest:
    payload: dict[str, Any] = {
        "package_version": package_version,
        "generator_version": generator_version,
        "seed": seed,
        "source_corpus_manifest_sha256": source_corpus_manifest_sha256,
        "case_count": case_count,
        "annotation_count": annotation_count,
        "adjudication_count": adjudication_count,
        "required_annotations_per_case": required_annotations_per_case,
        "counts_by_split": counts_by_split,
        "counts_by_domain": counts_by_domain,
        "counts_by_expected_finding": counts_by_expected_finding,
        "fixture_annotation_count": fixture_annotation_count,
        "independently_human_adjudicated": independently_human_adjudicated,
        "files": files,
    }
    hash_payload = dict(payload)
    hash_payload["files"] = [item.model_dump(mode="json") for item in files]
    return BenchmarkPackageManifest(
        **payload,
        content_sha256=_sha256_json(hash_payload),
    )


def _write_jsonl(path: Path, records: Iterable[BaseModel]) -> int:
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(record.model_dump_json())
            handle.write("\n")
            count += 1
    return count


def _query_sha256(text: str) -> str:
    normalized = " ".join(_TOKEN_RE.findall(text.casefold()))
    return _sha256_bytes(normalized.encode("utf-8"))


def _shingles(text: str, *, width: int = 4) -> frozenset[tuple[str, ...]]:
    tokens = _TOKEN_RE.findall(text.casefold())
    if not tokens:
        return frozenset()
    if len(tokens) < width:
        return frozenset({tuple(tokens)})
    return frozenset(
        tuple(tokens[index : index + width]) for index in range(len(tokens) - width + 1)
    )


def _jaccard(left: frozenset[tuple[str, ...]], right: frozenset[tuple[str, ...]]) -> float:
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def resolve_case_label(
    case_id: str,
    annotations: Iterable[CaseAnnotation],
    adjudication: CaseAdjudication | None = None,
    *,
    required_annotations: int = 2,
) -> ResolvedBenchmarkLabel | None:
    values = tuple(item for item in annotations if item.case_id == case_id)
    if adjudication is not None:
        if adjudication.case_id != case_id:
            raise ValueError("adjudication case_id mismatch")
        known_ids = {item.annotation_id for item in values}
        if not set(adjudication.resolved_annotation_ids).issubset(known_ids):
            raise ValueError("adjudication references unknown annotation IDs")
        return ResolvedBenchmarkLabel(
            case_id=case_id,
            disposition=adjudication.disposition,
            expected_alignment_status=adjudication.expected_alignment_status,
            expected_findings=adjudication.expected_findings,
            resolution="ADJUDICATED",
            supporting_annotation_ids=adjudication.resolved_annotation_ids,
            fixture_only=all(item.fixture_annotation for item in values),
        )
    if len(values) < required_annotations:
        return None
    annotators = {item.annotator_id for item in values}
    if len(annotators) < required_annotations:
        return None
    fingerprints = {item.label_fingerprint() for item in values}
    dispositions = {item.disposition for item in values}
    if len(dispositions) != 1:
        return None
    disposition = next(iter(dispositions))
    if disposition == AnnotationDisposition.ACCEPT and len(fingerprints) != 1:
        return None
    first = values[0]
    return ResolvedBenchmarkLabel(
        case_id=case_id,
        disposition=disposition,
        expected_alignment_status=first.expected_alignment_status,
        expected_findings=first.expected_findings,
        resolution="CONSENSUS",
        supporting_annotation_ids=tuple(item.annotation_id for item in values),
        fixture_only=all(item.fixture_annotation for item in values),
    )


def analyze_split_leakage(
    cases: Iterable[tuple[BenchmarkCaseRef, str]],
    *,
    threshold: float = 0.92,
    maximum_pairs: int = 100,
) -> LeakageReport:
    if not 0 <= threshold <= 1:
        raise ValueError("threshold must be between 0 and 1")
    records = tuple(cases)
    by_hash: dict[str, list[tuple[BenchmarkCaseRef, str]]] = defaultdict(list)
    for ref, text in records:
        by_hash[_query_sha256(text)].append((ref, text))
    pairs: list[LeakagePair] = []
    exact_count = 0
    for values in by_hash.values():
        splits = {item[0].split for item in values}
        if len(values) > 1 and len(splits) > 1:
            for left_index in range(len(values)):
                for right_index in range(left_index + 1, len(values)):
                    left, _ = values[left_index]
                    right, _ = values[right_index]
                    if left.split == right.split:
                        continue
                    exact_count += 1
                    if len(pairs) < maximum_pairs:
                        pairs.append(
                            LeakagePair(
                                left_case_id=left.case_id,
                                right_case_id=right.case_id,
                                left_split=left.split,
                                right_split=right.split,
                                similarity=1.0,
                                exact=True,
                            )
                        )
    shingle_cache = {ref.case_id: _shingles(text) for ref, text in records}
    near_count = 0
    # Compare only within the same domain to keep the check bounded and meaningful.
    by_domain: dict[str, list[BenchmarkCaseRef]] = defaultdict(list)
    for ref, _ in records:
        by_domain[ref.domain_id].append(ref)
    for domain_refs in by_domain.values():
        for left_index in range(len(domain_refs)):
            left = domain_refs[left_index]
            for right in domain_refs[left_index + 1 :]:
                if left.split == right.split or left.query_sha256 == right.query_sha256:
                    continue
                similarity = _jaccard(shingle_cache[left.case_id], shingle_cache[right.case_id])
                if similarity >= threshold:
                    near_count += 1
                    if len(pairs) < maximum_pairs:
                        pairs.append(
                            LeakagePair(
                                left_case_id=left.case_id,
                                right_case_id=right.case_id,
                                left_split=left.split,
                                right_split=right.split,
                                similarity=round(similarity, 6),
                                exact=False,
                            )
                        )
    return LeakageReport(
        case_count=len(records),
        exact_cross_split_duplicates=exact_count,
        near_cross_split_duplicates=near_count,
        threshold=threshold,
        pairs=tuple(pairs),
        passed=exact_count == 0,
    )


def _stable_split(group_key: str, seed: int) -> BenchmarkSplit:
    digest = hashlib.sha256(f"{seed}:{group_key}".encode()).digest()
    bucket = int.from_bytes(digest[:4], "big") % 10
    if bucket < 2:
        return BenchmarkSplit.DEVELOPMENT
    if bucket < 4:
        return BenchmarkSplit.VALIDATION
    return BenchmarkSplit.TEST


def _select_stratified_cases(
    store: CorpusStore,
    *,
    case_count: int,
    seed: int,
) -> list[CorpusCase]:
    eligible = [
        item
        for item in store.iter_cases()
        if item.kind in {CorpusCaseKind.CLEAN_SINGLE, CorpusCaseKind.CLEAN_MULTI}
    ]
    if case_count < 1 or case_count > len(eligible):
        raise ValueError(f"case_count must be between 1 and {len(eligible)}")
    grouped: dict[tuple[str, str], list[CorpusCase]] = defaultdict(list)
    for item in eligible:
        finding_key = "+".join(sorted(value.value for value in item.expected_findings))
        grouped[(item.domain_id, finding_key)].append(item)
    rng = random.Random(seed)
    for values in grouped.values():
        rng.shuffle(values)
    ordered_groups = sorted(grouped)
    selected: list[CorpusCase] = []
    offsets: Counter[tuple[str, str]] = Counter()
    while len(selected) < case_count:
        progressed = False
        for key in ordered_groups:
            index = offsets[key]
            values = grouped[key]
            if index >= len(values):
                continue
            selected.append(values[index])
            offsets[key] += 1
            progressed = True
            if len(selected) == case_count:
                break
        if not progressed:
            break
    if len(selected) != case_count:
        raise ValueError("unable to select requested stratified case count")
    return selected


def generate_fixture_benchmark_package(
    corpus_root: str | Path,
    output_root: str | Path,
    *,
    case_count: int = 1_200,
    seed: int = DEFAULT_BENCHMARK_SEED,
    overwrite: bool = False,
) -> BenchmarkPackageManifest:
    store = CorpusStore(corpus_root)
    store.verify_integrity(validate_records=True)
    output = Path(output_root)
    if output.exists():
        if not overwrite:
            raise FileExistsError(f"benchmark package already exists: {output}")
        shutil.rmtree(output)
    output.mkdir(parents=True)
    selected = _select_stratified_cases(store, case_count=case_count, seed=seed)
    cases: list[BenchmarkCaseRef] = []
    annotations: list[CaseAnnotation] = []
    for item in selected:
        query_hash = _query_sha256(item.query_text)
        # Exact duplicate query texts are assigned as one group so they cannot leak
        # across development, validation, and test splits.
        split = _stable_split(f"{item.domain_id}:{query_hash}", seed)
        ref = BenchmarkCaseRef(
            case_id=f"bench_{item.case_id}",
            source_case_id=item.case_id,
            domain_id=item.domain_id,
            split=split,
            query_sha256=query_hash,
            policy_semantic_hash=item.policy_semantic_hash,
            expected_alignment_status=item.expected_alignment_status,
            gold_claim_count=len(item.gold_claims),
            tags=item.tags,
            naturalistic=False,
        )
        cases.append(ref)
        for annotator in ("fixture_annotator_a", "fixture_annotator_b"):
            annotations.append(
                CaseAnnotation(
                    annotation_id=f"ann_{annotator}_{item.case_id}",
                    case_id=ref.case_id,
                    annotator_id=annotator,
                    disposition=AnnotationDisposition.ACCEPT,
                    expected_alignment_status=item.expected_alignment_status,
                    expected_findings=item.expected_findings,
                    confidence=AnnotationConfidence.HIGH,
                    rationale=(
                        "Generated regression annotation copied from the deterministic corpus gold "
                        "label. This is not an independent human judgment."
                    ),
                    evidence_notes=("fixture-only", "synthetic-source"),
                    created_at="2026-07-19T00:00:00Z",
                    fixture_annotation=True,
                )
            )
    case_path = output / "cases.jsonl"
    annotation_path = output / "annotations.jsonl"
    _write_jsonl(case_path, cases)
    _write_jsonl(annotation_path, annotations)
    files = (
        BenchmarkFile(
            relative_path=case_path.name,
            record_type="cases",
            record_count=len(cases),
            byte_count=case_path.stat().st_size,
            sha256=_sha256_file(case_path),
        ),
        BenchmarkFile(
            relative_path=annotation_path.name,
            record_type="annotations",
            record_count=len(annotations),
            byte_count=annotation_path.stat().st_size,
            sha256=_sha256_file(annotation_path),
        ),
    )
    finding_counts = Counter(
        finding.value for item in selected for finding in item.expected_findings
    )
    manifest = create_benchmark_manifest(
        seed=seed,
        source_corpus_manifest_sha256=_sha256_file(Path(corpus_root) / "manifest.json"),
        case_count=len(cases),
        annotation_count=len(annotations),
        adjudication_count=0,
        required_annotations_per_case=2,
        counts_by_split=dict(Counter(item.split.value for item in cases)),
        counts_by_domain=dict(Counter(item.domain_id for item in cases)),
        counts_by_expected_finding=dict(finding_counts),
        fixture_annotation_count=len(annotations),
        independently_human_adjudicated=False,
        files=files,
    )
    (output / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    (output / "manifest.sha256").write_text(
        f"{_sha256_file(output / 'manifest.json')}  manifest.json\n", encoding="utf-8"
    )
    (output / "README.md").write_text(
        "# PolicyLogicBench adjudication fixture v0.1\n\n"
        "This package exercises benchmark governance, split sealing, annotation consensus, "
        "and integrity checks. Its labels are deterministic fixtures copied from the synthetic "
        "corpus; they are **not** independent human adjudications and cannot support real-world "
        "soundness claims.\n",
        encoding="utf-8",
    )
    return manifest


class BenchmarkPackageStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.manifest = BenchmarkPackageManifest.model_validate_json(
            (self.root / "manifest.json").read_text(encoding="utf-8")
        )
        self._cases: dict[str, BenchmarkCaseRef] | None = None
        self._annotations: dict[str, list[CaseAnnotation]] | None = None
        self._adjudications: dict[str, CaseAdjudication] | None = None

    def _file(self, record_type: str) -> BenchmarkFile | None:
        return next((item for item in self.manifest.files if item.record_type == record_type), None)

    def _path(self, relative_path: str) -> Path:
        candidate = Path(relative_path)
        if candidate.is_absolute():
            raise BenchmarkIntegrityError(
                f"absolute benchmark path is not allowed: {relative_path}"
            )
        resolved = (self.root / candidate).resolve(strict=False)
        if not resolved.is_relative_to(self.root):
            raise BenchmarkIntegrityError(f"benchmark path escapes root: {relative_path}")
        return resolved

    def iter_cases(self) -> Iterator[BenchmarkCaseRef]:
        descriptor = self._file("cases")
        if descriptor is None:
            return
        with self._path(descriptor.relative_path).open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    yield BenchmarkCaseRef.model_validate_json(line)

    def iter_annotations(self) -> Iterator[CaseAnnotation]:
        descriptor = self._file("annotations")
        if descriptor is None:
            return
        with self._path(descriptor.relative_path).open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    yield CaseAnnotation.model_validate_json(line)

    def iter_adjudications(self) -> Iterator[CaseAdjudication]:
        descriptor = self._file("adjudications")
        if descriptor is None:
            return
        with self._path(descriptor.relative_path).open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    yield CaseAdjudication.model_validate_json(line)

    def _load(self) -> None:
        if self._cases is None:
            self._cases = {item.case_id: item for item in self.iter_cases()}
        if self._annotations is None:
            grouped: dict[str, list[CaseAnnotation]] = defaultdict(list)
            for item in self.iter_annotations():
                grouped[item.case_id].append(item)
            self._annotations = dict(grouped)
        if self._adjudications is None:
            self._adjudications = {item.case_id: item for item in self.iter_adjudications()}

    def resolved_labels(self) -> dict[str, ResolvedBenchmarkLabel]:
        self._load()
        assert self._cases is not None and self._annotations is not None
        assert self._adjudications is not None
        resolved: dict[str, ResolvedBenchmarkLabel] = {}
        for case_id in self._cases:
            value = resolve_case_label(
                case_id,
                self._annotations.get(case_id, ()),
                self._adjudications.get(case_id),
                required_annotations=self.manifest.required_annotations_per_case,
            )
            if value is not None:
                resolved[case_id] = value
        return resolved

    def verify_integrity(
        self,
        *,
        source_corpus_root: str | Path | None = None,
        leakage_threshold: float = 0.92,
    ) -> BenchmarkValidationReport:
        if _sha256_json(_canonical_manifest_payload(self.manifest)) != self.manifest.content_sha256:
            raise BenchmarkIntegrityError("benchmark manifest content hash mismatch")
        for descriptor in self.manifest.files:
            path = self._path(descriptor.relative_path)
            if not path.is_file():
                raise BenchmarkIntegrityError(f"missing benchmark file: {descriptor.relative_path}")
            if path.stat().st_size != descriptor.byte_count:
                raise BenchmarkIntegrityError(f"byte count mismatch: {descriptor.relative_path}")
            if _sha256_file(path) != descriptor.sha256:
                raise BenchmarkIntegrityError(f"sha256 mismatch: {descriptor.relative_path}")
            if descriptor.record_type in {"cases", "annotations", "adjudications"}:
                with path.open(encoding="utf-8") as handle:
                    record_count = sum(1 for line in handle if line.strip())
                if record_count != descriptor.record_count:
                    raise BenchmarkIntegrityError(
                        f"record count mismatch: {descriptor.relative_path}"
                    )
        self._load()
        assert self._cases is not None and self._annotations is not None
        assert self._adjudications is not None
        if len(self._cases) != self.manifest.case_count:
            raise BenchmarkIntegrityError("case count mismatch")
        annotation_count = sum(len(values) for values in self._annotations.values())
        if annotation_count != self.manifest.annotation_count:
            raise BenchmarkIntegrityError("annotation count mismatch")
        if len(self._adjudications) != self.manifest.adjudication_count:
            raise BenchmarkIntegrityError("adjudication count mismatch")
        known_cases = set(self._cases)
        if any(case_id not in known_cases for case_id in self._annotations):
            raise BenchmarkIntegrityError("annotation references unknown benchmark case")
        if any(case_id not in known_cases for case_id in self._adjudications):
            raise BenchmarkIntegrityError("adjudication references unknown benchmark case")
        resolved = self.resolved_labels()
        source_binding_valid = source_corpus_root is None
        texts: list[tuple[BenchmarkCaseRef, str]] = []
        if source_corpus_root is not None:
            source = CorpusStore(source_corpus_root)
            source.verify_integrity(validate_records=True)
            if _sha256_file(Path(source_corpus_root) / "manifest.json") != (
                self.manifest.source_corpus_manifest_sha256
            ):
                raise BenchmarkIntegrityError("source corpus manifest binding mismatch")
            for ref in self._cases.values():
                source_case = source.get_case(ref.source_case_id)
                if source_case.domain_id != ref.domain_id:
                    raise BenchmarkIntegrityError(f"domain mismatch for {ref.case_id}")
                if source_case.policy_semantic_hash != ref.policy_semantic_hash:
                    raise BenchmarkIntegrityError(f"policy hash mismatch for {ref.case_id}")
                if _query_sha256(source_case.query_text) != ref.query_sha256:
                    raise BenchmarkIntegrityError(f"query hash mismatch for {ref.case_id}")
                texts.append((ref, source_case.query_text))
            source_binding_valid = True
        leakage = (
            analyze_split_leakage(texts, threshold=leakage_threshold)
            if texts
            else LeakageReport(
                case_count=len(self._cases),
                exact_cross_split_duplicates=0,
                near_cross_split_duplicates=0,
                threshold=leakage_threshold,
                pairs=(),
                passed=True,
            )
        )
        unresolved = len(self._cases) - len(resolved)
        excluded = sum(
            item.disposition == AnnotationDisposition.EXCLUDE for item in resolved.values()
        )
        fixture_only = sum(item.fixture_only for item in resolved.values())
        warnings: list[str] = []
        if not self.manifest.independently_human_adjudicated:
            warnings.append("package is not independently human-adjudicated")
        if fixture_only:
            warnings.append(f"{fixture_only} resolved cases rely only on fixture annotations")
        if leakage.near_cross_split_duplicates:
            warnings.append(
                f"{leakage.near_cross_split_duplicates} near-duplicate cross-split pairs detected"
            )
        return BenchmarkValidationReport(
            package_version=self.manifest.package_version,
            case_count=len(self._cases),
            resolved_case_count=len(resolved),
            excluded_case_count=excluded,
            unresolved_case_count=unresolved,
            fixture_only_case_count=fixture_only,
            integrity_valid=True,
            source_binding_valid=source_binding_valid,
            leakage=leakage,
            warnings=tuple(warnings),
        )
