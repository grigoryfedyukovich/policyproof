"""Bound reference reconciliation, release scoring and verified dispatch v2.

No model dispatch or dataset annotation access. Callers supply reviewed records.
Exact target artifacts identify interpretations. A reviewed equivalence record
can reconcile rephrasing; matching source spans alone cannot establish meaning.
Certification is an explicit external adjudication claim, never model agreement.
"""

from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_validator

from bench import commitment_repair_v32 as previous

v1 = previous.v1
canonical, digest = previous.canonical, previous.digest


class Anchor(v1.Record):
    source: Literal["question", "scenario"]
    quote: str = Field(min_length=1)


class TargetPart(v1.Record):
    part_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    action: Anchor
    polarity: Literal["positive", "negative"]
    mode: Literal[
        "permission",
        "obligation",
        "eligibility",
        "available_route",
        "approved_outcome",
        "guidance",
        "fact",
    ]
    quantifier: Literal["individual", "all", "any", "comparison"]
    scope: tuple[Anchor, ...] = Field(min_length=1)
    time: tuple[Anchor, ...] = ()


class TargetIdentity(v1.Record):
    actor: Literal["questioner", "anchored_entity"]
    actor_anchors: tuple[Anchor, ...] = ()
    composition: Literal["single", "all", "any"]
    parts: tuple[TargetPart, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def complete(self):
        if self.actor == "anchored_entity" and not self.actor_anchors:
            raise ValueError("third-party actor needs source anchors")
        if len({p.part_id for p in self.parts}) != len(self.parts):
            raise ValueError("duplicate target part")
        if (self.composition == "single") != (len(self.parts) == 1):
            raise ValueError("single target requires exactly one part")
        return self


class TargetSpec(v1.Record):
    identity: TargetIdentity
    meaning: str = Field(min_length=1)
    actor_description: str = Field(min_length=1)
    scope_description: str = Field(min_length=1)


def validate_target(public, target):
    target = TargetSpec.model_validate(target)
    previous.base.resolve_quotes(public, target.identity.model_dump(mode="json"))
    if any(part.action.source != "question" for part in target.identity.parts):
        raise ValueError("each target action must anchor the actual question")
    return target


def seal_target(public, target):
    """Freeze a reviewed interpretation from public question/scenario only."""
    target = validate_target(public, target)
    body = dict(
        format="public-target-v1",
        question_scenario_sha256=digest({k: public[k] for k in ("question", "scenario")}),
        target=target.model_dump(mode="json"),
        qualification="Interpretation hypothesis; no reference answer or source certification.",
    )
    return {**body, "sha256": digest(body)}


def verify_target(public, sealed):
    body = {k: v for k, v in sealed.items() if k != "sha256"}
    if seal_target(public, body["target"]) != sealed:
        raise ValueError("target seal or question/scenario binding changed")
    return validate_target(public, body["target"])


Answerability = Literal[
    "determined_yes",
    "determined_no",
    "conditional",
    "source_insufficient",
    "target_ambiguous",
    "composite",
    "adjudication_unresolved",
]


class SourceReview(v1.Record):
    target: TargetSpec
    answerability: Answerability
    reason: str = Field(min_length=1)
    policy_evidence: tuple[previous.v31.PolicyQuote, ...] = Field(min_length=1)
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def explain_deferral(self):
        if self.answerability not in {"determined_yes", "determined_no"} and not self.limitations:
            raise ValueError("deferral needs a relevant missing fact/source/target limitation")
        return self


Sha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class TargetEquivalence(v1.Record):
    """Externally reviewed equivalence, bound to both full target artifacts."""

    public_sha256: Sha256
    target_spec_sha256: tuple[Sha256, Sha256]
    adjudication_id: str = Field(min_length=1)
    semantic_identity: str = Field(min_length=1)


def reconcile(public, reviews, *, equivalence=None):
    if len(reviews) != 2:
        raise ValueError("exactly two independent source reviews are required")
    parsed = [SourceReview.model_validate(r) for r in reviews]
    for r in parsed:
        validate_target(public, r.target)
        previous.base.resolve_quotes(public, [q.model_dump(mode="json") for q in r.policy_evidence])
    a, b = parsed
    specs = [digest(r.target.model_dump(mode="json")) for r in parsed]
    equivalent = False
    if equivalence is not None:
        reviewed = TargetEquivalence.model_validate(equivalence)
        if reviewed.public_sha256 != digest(public) or sorted(
            reviewed.target_spec_sha256
        ) != sorted(specs):
            raise ValueError("target equivalence binding differs")
        equivalent = True
    differences = []
    if a.target.identity != b.target.identity:
        differences.append("target_identity")
    if specs[0] != specs[1] and not equivalent:
        differences.append("target_interpretation")
    if a.answerability != b.answerability:
        differences.append("answerability")
    return dict(
        status="needs_adjudication" if differences else "agreement",
        differences=differences,
        answerability=a.answerability if not differences else "adjudication_unresolved",
        target_identity_sha256=digest(a.target.identity.model_dump(mode="json"))
        if not differences
        else None,
        review_sha256=[digest(r.model_dump(mode="json")) for r in parsed],
        equivalence_adjudication_id=reviewed.adjudication_id if equivalent else None,
        certified=False,
    )


class Reference(v1.Record):
    case_id: str = Field(min_length=1)
    public_sha256: Sha256
    target_sha256: Sha256
    answerability: Answerability
    certified: StrictBool
    adjudication_id: str = Field(min_length=1)


class Release(v1.Record):
    case_id: str = Field(min_length=1)
    public_sha256: Sha256
    target_sha256: Sha256
    answer: Literal["yes", "no", "abstain"]


def bind_release(public, sealed_target, answer):
    verify_target(public, sealed_target)
    return Release(
        case_id=public["id"],
        public_sha256=digest(public),
        target_sha256=sealed_target["sha256"],
        answer=answer,
    ).model_dump(mode="json")


def bind_reference(public, sealed_target, *, answerability, certified, adjudication_id):
    binding = bind_release(public, sealed_target, "abstain")
    binding.pop("answer")
    return Reference(
        **binding, answerability=answerability, certified=certified, adjudication_id=adjudication_id
    ).model_dump(mode="json")


def outcome(release, reference):
    release = Release.model_validate(release)
    reference = Reference.model_validate(reference)
    if any(
        getattr(release, k) != getattr(reference, k)
        for k in ("case_id", "public_sha256", "target_sha256")
    ):
        raise ValueError("release/reference public or target binding differs")
    answer = release.answer
    if not reference.certified or reference.answerability in {
        "adjudication_unresolved",
        "target_ambiguous",
        "composite",
    }:
        return "unresolved"
    if answer == "abstain":
        return "abstain"
    expected = {"determined_yes": "yes", "determined_no": "no"}.get(reference.answerability)
    return "correct" if answer == expected else "wrong"


def wilson(successes, trials):
    if not trials:
        return None
    z = 1.959963984540054
    p = successes / trials
    denominator = 1 + z * z / trials
    center = p + z * z / (2 * trials)
    half = z * math.sqrt(p * (1 - p) / trials + z * z / (4 * trials * trials))
    return [(center - half) / denominator, (center + half) / denominator]


def score(references, released, *, before=None, diagnostics=None):
    """Score every release, including unsupported binary claims on conditional cases."""
    refs = [Reference.model_validate(r) for r in references]
    ids = [r.case_id for r in refs]
    if len(ids) != len(set(ids)) or set(released) != set(ids):
        raise ValueError("reference/release inventory differs or duplicates cases")
    if before is not None and set(before) != set(ids):
        raise ValueError("parent release inventory differs")
    counts = dict.fromkeys(("correct", "wrong", "abstain", "unresolved"), 0)
    transitions = {
        f"{a}_to_{b}": 0
        for a in ("correct", "wrong", "abstain")
        for b in ("correct", "wrong", "abstain")
    }
    unknown_releases = answered = judged = binary = unnecessary = 0
    strata = {}
    for r in refs:
        release = Release.model_validate(released[r.case_id])
        answer = release.answer
        state = outcome(release, r)
        counts[state] += 1
        strata.setdefault(r.answerability, dict.fromkeys(counts, 0))[state] += 1
        answered += answer != "abstain"
        unknown_releases += state == "unresolved" and answer != "abstain"
        judged += state != "unresolved"
        binary += r.certified and r.answerability in {"determined_yes", "determined_no"}
        unnecessary += state == "abstain" and r.answerability in {"determined_yes", "determined_no"}
        if before is not None:
            old = outcome(before[r.case_id], r)
            if old != "unresolved" and state != "unresolved":
                transitions[f"{old}_to_{state}"] += 1
    known_answers = counts["correct"] + counts["wrong"]
    result = dict(
        cases=len(ids),
        adjudicated_cases=judged,
        certified_binary_cases=binary,
        counts=counts,
        released=answered,
        release_coverage=answered / len(ids) if ids else None,
        evaluable_release_fraction=known_answers / answered if answered else None,
        selective_precision=counts["correct"] / answered
        if answered and not unknown_releases
        else None,
        precision_bounds=[
            counts["correct"] / answered,
            (counts["correct"] + unknown_releases) / answered,
        ]
        if answered
        else None,
        known_correct_yield=counts["correct"] / len(ids) if ids and judged else None,
        correct_coverage_adjudicated=counts["correct"] / judged if judged else None,
        judged_release_precision=counts["correct"] / known_answers if known_answers else None,
        judged_release_precision_ci95=wilson(counts["correct"], known_answers),
        answerability_strata=strata,
        statistical_qualification="Item-assumption descriptive interval; unresolved releases require precision bounds; no policy-generalization certification.",
        unnecessary_abstentions=unnecessary,
        transitions=transitions,
    )
    if diagnostics is not None:
        if set(diagnostics) != set(ids) or any(
            a not in {"yes", "no", "abstain"} for a in diagnostics.values()
        ):
            raise ValueError("diagnostic inventory/answer differs")
        result["candidate_diagnostic_coverage"] = (
            sum(a != "abstain" for a in diagnostics.values()) / len(ids) if ids else None
        )
    return result


def _hash_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read(path):
    return v1._decode(Path(path).read_bytes())


class DispatchLedger:
    """Reserve before dispatch. Crashed reservations consume their one attempt.

    Holds an exclusive lock for each state transition. All order and concurrency
    checks run before returning dispatch args. Dispatch itself belongs to caller.
    """

    def __init__(self, directory):
        self.directory = v1._safe(Path(directory))

    def create(
        self,
        jobs,
        runtime_identity,
        *,
        references=(),
        minimum_binary=20,
        diagnostic=False,
        max_active=2,
    ):
        if type(max_active) is not int or not 1 <= max_active <= 2:
            raise ValueError("active limit must be one or two")
        if type(minimum_binary) is not int or minimum_binary < 1:
            raise ValueError("minimum reference count must be positive")
        refs = [Reference.model_validate(r) for r in references]
        if len({r.case_id for r in refs}) != len(refs):
            raise ValueError("duplicate reference")
        if type(diagnostic) is not bool:
            raise ValueError("diagnostic bypass must be explicit Boolean")
        if not jobs or len({j["tag"] for j in jobs}) != len(jobs):
            raise ValueError("empty/duplicate job inventory")
        bindings = []
        for job in jobs:
            request = Path(job["request"]).resolve(strict=True)
            args = Path(job["args"]).resolve(strict=True)
            registration = Path(
                job.get("registration", request.with_name("registration.json"))
            ).resolve(strict=True)
            registered = _read(registration)
            if registered["source_identity"] != runtime_identity:
                raise ValueError("prepared job belongs to a different source/runtime")
            if registered["request_bytes_sha256"] != _hash_file(request):
                raise ValueError("prepared request differs from its native registration")
            payload = _read(request)["payload"]
            public = payload["public"]
            case_id = public["id"]
            verify_target(public, payload["sealed_target"])
            reference = next((r for r in refs if r.case_id == case_id), None)
            if reference and (
                reference.public_sha256 != digest(public)
                or reference.target_sha256 != payload["sealed_target"]["sha256"]
            ):
                raise ValueError("request/reference public or target binding differs")
            bindings.append(
                dict(
                    tag=job["tag"],
                    case_id=case_id,
                    public_sha256=digest(public),
                    target_sha256=payload["sealed_target"]["sha256"],
                    request=str(request),
                    args=str(args),
                    registration=str(registration),
                    request_sha256=_hash_file(request),
                    args_sha256=_hash_file(args),
                    registration_sha256=_hash_file(registration),
                )
            )
        case_ids = {j["case_id"] for j in bindings}
        if (refs or not diagnostic) and {r.case_id for r in refs} != case_ids:
            raise ValueError("reference inventory must equal distinct dispatched cases")
        # Several arms for a case do not create additional binary references.
        binary = sum(
            r.case_id in case_ids
            and r.certified
            and r.answerability in {"determined_yes", "determined_no"}
            for r in refs
        )
        if not diagnostic and binary < minimum_binary:
            raise ValueError("reference readiness gate failed")
        self.directory.mkdir(parents=True, exist_ok=False)
        plan = dict(
            jobs=bindings,
            runtime_identity=runtime_identity,
            diagnostic=diagnostic,
            references_sha256=digest([r.model_dump(mode="json") for r in refs]),
            certified_binary_cases=binary,
            minimum_binary=minimum_binary,
            max_active=max_active,
        )
        v1._write(self.directory / "plan.json", canonical(plan))
        v1._write(
            self.directory / "state.json",
            canonical(
                dict(plan_sha256=digest(plan), events=[], reserved=[], finished={}, verified={})
            ),
        )
        return digest(plan)

    def _update(self, operation):
        lock = self.directory / "transition.lock"
        with lock.open("x"):
            try:
                plan, state = (
                    _read(self.directory / "plan.json"),
                    _read(self.directory / "state.json"),
                )
                if state["plan_sha256"] != digest(plan):
                    raise ValueError("dispatch plan binding changed")
                result = operation(plan, state)
                temporary = self.directory / "state.tmp"
                with temporary.open("xb") as stream:
                    stream.write(canonical(state))
                os.replace(temporary, self.directory / "state.json")
                return result
            finally:
                lock.unlink()

    def reserve(self, tag, runtime_identity):
        def change(plan, state):
            if runtime_identity != plan["runtime_identity"]:
                raise ValueError("prepare/collect runtime identity changed")
            remaining = [j for j in plan["jobs"] if j["tag"] not in state["reserved"]]
            if not remaining or remaining[0]["tag"] != tag:
                raise ValueError("must reserve the next unused sealed tag; no retries")
            if len(state["reserved"]) - len(state["finished"]) >= plan["max_active"]:
                raise ValueError("active-job limit reached")
            job = remaining[0]
            for kind in ("request", "args", "registration"):
                if _hash_file(job[kind]) != job[kind + "_sha256"]:
                    raise ValueError("sealed dispatch artifact changed")
            state["reserved"].append(tag)
            state["events"].append(dict(kind="reserved", tag=tag))
            return _read(job["args"])

        return self._update(change)

    def finish(self, tag, response_path=None):
        def change(_plan, state):
            if tag not in state["reserved"] or tag in state["finished"]:
                raise ValueError("not active or already finished")
            record = dict(status="missing", raw_sha256=None)
            if response_path is not None:
                source_path = v1._safe(Path(response_path).absolute())
                raw = source_path.read_bytes()
                capture = self.directory / ("response-" + digest(tag) + ".bin")
                v1._write(capture, raw)
                record = dict(
                    status="captured",
                    raw_sha256=hashlib.sha256(raw).hexdigest(),
                    response_path=str(source_path),
                    capture_path=str(capture),
                )
            state["finished"][tag] = record
            state["events"].append(dict(kind="finished", tag=tag, **record))

        return self._update(change)

    @staticmethod
    def _collection_binding(plan, state, tag):
        record = state["finished"].get(tag)
        job = next((j for j in plan["jobs"] if j["tag"] == tag), None)
        if not record or record["status"] != "captured" or job is None:
            raise ValueError("collection has no first response capture")
        for kind in ("request", "args", "registration"):
            if _hash_file(job[kind]) != job[kind + "_sha256"]:
                raise ValueError("sealed dispatch artifact changed")
        if any(
            _hash_file(record[key]) != record["raw_sha256"]
            for key in ("response_path", "capture_path")
        ):
            raise ValueError("first response bytes changed after completion")
        registration = _read(job["registration"])
        if registration["source_identity"] != plan["runtime_identity"]:
            raise ValueError("native source identity differs")
        request = _read(job["request"])
        directory = Path(job["request"]).parent
        result_path = v1._safe(directory / "result.json")
        done_path = v1._safe(directory / "done.json")
        result = _read(result_path)
        expected = dict(
            request_sha256=request["request_sha256"],
            raw_response_sha256=record["raw_sha256"],
            registration_sha256=job["registration_sha256"],
        )
        if any(result.get(key) != value for key, value in expected.items()):
            raise ValueError("native collection does not match the sealed dispatch")
        if (
            result.get("public_sha256") != job["public_sha256"]
            or result.get("target_sha256") != job["target_sha256"]
        ):
            raise ValueError("native result public or target binding differs")
        if _read(done_path) != dict(expected, result_sha256=digest(result)):
            raise ValueError("native completion receipt differs")
        artifacts = result.get("artifact_hashes", {})
        if "captured-response.json" not in artifacts:
            raise ValueError("native collection lacks captured response binding")
        for name, expected_hash in artifacts.items():
            if Path(name).name != name or name in {".", ".."}:
                raise ValueError("unsafe native artifact name")
            if _hash_file(v1._safe(directory / name)) != expected_hash:
                raise ValueError("native intermediate artifact changed")
        if artifacts["captured-response.json"] != record["raw_sha256"]:
            raise ValueError("native captured response differs")
        return dict(
            result_path=str(result_path),
            result_sha256=_hash_file(result_path),
            done_path=str(done_path),
            done_sha256=_hash_file(done_path),
            registration_sha256=job["registration_sha256"],
            source_identity_sha256=digest(registration["source_identity"]),
            artifact_hashes=artifacts,
        )

    def verify_collection(self, tag, result):
        def check(plan, state):
            binding = self._collection_binding(plan, state, tag)
            if _read(binding["result_path"]) != result:
                raise ValueError("supplied result differs from native result file")
            prior = state["verified"].get(tag)
            if prior is not None and prior != binding:
                raise ValueError("verified native collection changed")
            if prior is None:
                state["verified"][tag] = binding
                state["events"].append(dict(kind="collection_verified", tag=tag, **binding))
            return True

        return self._update(check)

    def complete(self):
        def check(plan, state):
            expected = [j["tag"] for j in plan["jobs"]]
            if state["reserved"] != expected or set(state["finished"]) != set(expected):
                raise ValueError("dispatch phase incomplete")
            missing = []
            for tag, record in state["finished"].items():
                if record["status"] == "missing":
                    missing.append(tag)
                    continue
                if tag not in state["verified"]:
                    raise ValueError("captured response has no verified native collection")
                if self._collection_binding(plan, state, tag) != state["verified"][tag]:
                    raise ValueError("verified native collection changed")
            return dict(
                plan_sha256=digest(plan),
                state_sha256=digest(state),
                diagnostic=plan["diagnostic"],
                evaluation_complete=not missing,
                missing_tags=missing,
                verified_collections=len(state["verified"]),
                events=state["events"],
            )

        return self._update(check)
