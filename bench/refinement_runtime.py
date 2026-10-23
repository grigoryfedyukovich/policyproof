"""Filesystem adapter for the generic bounded controller; no benchmark scoring."""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
from contextlib import contextmanager, redirect_stdout
from pathlib import Path

from app.refinement.controller import (
    Budget,
    Controller,
    Reason,
    RefinementStopped,
    State,
    ValidationReceipt,
    fingerprint,
)
from app.refinement.planner import Owner

BASE = {"car": "formalize_car.json", "scenario": "scenario.json", "question": "question.json"}
PHASE_OWNERS = {
    "refine_car": Owner.CAR,
    "core_check": Owner.CAR,
    "refine_scenario": Owner.SCENARIO,
    "refine_scenario_grounding": Owner.SCENARIO,
    "refine_question": Owner.QUESTION,
    "refine_policy_materiality": Owner.CAR,
    "refine_proof_trust": Owner.CAR,
    "refine_target_fidelity": Owner.QUESTION,
    "refine_action_identity": Owner.CAR,
}
IDENTITIES = {
    "proposal_id",
    "translator_id",
    "policy_model_id",
    "policy_semantic_hash",
    "schema_version",
}


def normalized_payload(value):
    if isinstance(value, dict):
        return {k: normalized_payload(v) for k, v in value.items() if k not in IDENTITIES}
    if isinstance(value, (tuple, list)):
        return [normalized_payload(v) for v in value]
    return value


class RefinementRuntime:
    filename = ".refinement_controller.json"

    def __init__(
        self,
        bundle: Path,
        *,
        policy: str,
        scenario: str,
        question: str,
        semantic_view,
        split_prompt,
        validate_generation,
        total: int | None = None,
        per_owner: int | None = None,
    ):
        self.bundle = Path(bundle).resolve()
        self.context = {"policy": policy, "scenario": scenario, "question": question}
        self.context_hash = fingerprint(self.context)
        self.semantic_view = semantic_view
        self.split_prompt = split_prompt
        self.validate_generation = validate_generation
        self.total, self.per_owner = total, per_owner
        self.rebuilding = False
        with self.edit():
            pass  # initialize/validate/reconcile before any CLI-side mutation

    def generation(self, bundle: Path | None = None):
        folder = bundle or self.bundle
        return {
            phase: json.loads((folder / name).read_text(encoding="utf-8"))
            for phase, name in BASE.items()
        }

    def digest(self, generation):
        return fingerprint({phase: self.semantic_view(phase, generation[phase]) for phase in BASE})

    @contextmanager
    def edit(self):
        lock = self.bundle / ".refinement_controller.lock"
        try:
            lock.mkdir()
        except FileExistsError as exc:
            raise ValueError(
                "refinement controller is locked; verify the prior process exited before removing its lock"
            ) from exc
        try:
            path = self.bundle / self.filename
            actual = self.digest(self.generation())
            if path.is_file():
                controller = Controller(State.model_validate_json(path.read_text(encoding="utf-8")))
                if controller.state.context_hash != self.context_hash:
                    raise ValueError(
                        "policy/scenario/question source changed; start a fresh baseline"
                    )
                budget = controller.state.budget
                if (self.total is not None and self.total != budget.total) or (
                    self.per_owner is not None and self.per_owner != budget.per_owner
                ):
                    raise ValueError(
                        "session budget is immutable; use a fresh baseline for another budget"
                    )
            else:
                controller = Controller.start(
                    self.context_hash,
                    actual,
                    Budget(
                        total=self.total if self.total is not None else 6,
                        per_owner=self.per_owner if self.per_owner is not None else 2,
                    ),
                )
            controller.reconcile(actual)
            try:
                yield controller
            finally:
                fd, temporary = tempfile.mkstemp(prefix=".controller-", dir=self.bundle)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as file:
                        file.write(controller.state.model_dump_json(indent=2) + "\n")
                        file.flush()
                        os.fsync(file.fileno())
                    os.replace(temporary, path)
                finally:
                    Path(temporary).unlink(missing_ok=True)
        finally:
            lock.rmdir()

    def issue(self, phase, payload):
        if phase not in PHASE_OWNERS or self.rebuilding:
            return None
        with self.edit() as controller:
            return controller.reserve(
                PHASE_OWNERS[phase], phase, fingerprint(normalized_payload(payload))
            )

    def request_for(self, controller, phase):
        if controller.state.stop_reason not in {None, Reason.EXHAUSTED}:
            raise RefinementStopped(controller.state.stop_reason)
        prompt = self.bundle / f"{phase}.prompt.txt"
        manifest = json.loads((self.bundle / "manifest.json").read_text(encoding="utf-8"))
        expected = ((manifest.get("phases") or {}).get(phase) or {}).get("prompt_sha256")
        import hashlib

        if not expected or hashlib.sha256(prompt.read_bytes()).hexdigest() != expected:
            raise ValueError(f"missing or changed issued prompt for {phase}")
        _, payload = self.split_prompt(self.bundle, phase)
        digest = fingerprint(normalized_payload(payload))
        matches = [
            r
            for r in controller.state.requests
            if r.kind == phase
            and r.defect_hash == digest
            and r.status == "pending"
            and r.generation_hash == controller.state.current_generation
        ]
        if len(matches) != 1:
            raise ValueError(
                f"no current issued request for {phase}; regenerate refinement on a fresh/current bundle"
            )
        return matches[0].request_id

    def input_snapshot(self):
        import hashlib

        names = set(BASE.values()) | {"manifest.json", "core_check.json", "core_check.prompt.txt"}
        names |= {
            "scenario_grounding_preview.json",
            "action_identity_preview.json",
            "policy_materiality_preview.json",
            "proof_trust_preview.json",
            "target_fidelity_preview.json",
            "consolidated_trust_preview.json",
        }
        names |= {f"{phase}.prompt.txt" for phase in ("formalize_car", "scenario", "question")}
        paths = {self.bundle / name for name in names if (self.bundle / name).is_file()}
        paths |= {
            p for p in self.bundle.glob("refine_*") if p.is_file() and p.suffix in {".json", ".txt"}
        }
        preview = self.bundle / ".refinement_preview"
        if preview.is_dir():
            paths |= {
                p for p in preview.rglob("*") if p.is_file() and p.suffix in {".json", ".txt"}
            }
        if any(p.is_symlink() for p in paths):
            raise ValueError("symlink application input is not allowed")
        return {
            p.relative_to(self.bundle).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(paths)
        }

    def check_snapshot(self, expected):
        if self.input_snapshot() != expected:
            raise ValueError(
                "application input changed during preflight; no live application performed"
            )

    def _copy(self, destination):
        shutil.copytree(
            self.bundle,
            destination,
            ignore=shutil.ignore_patterns(
                self.filename, ".refinement_controller.lock", "refinement_history"
            ),
        )

    def preview(self, operation):
        """CAR previews spend the existing CAR request; dependent rebuilds are included."""
        with self.edit() as controller:
            request_id = self.request_for(controller, "refine_car")
            original_inputs = self.input_snapshot()
            self.rebuilding = True
            try:
                with tempfile.TemporaryDirectory(prefix="policyproof-car-preflight-") as temp:
                    candidate = Path(temp) / "bundle"
                    self._copy(candidate)
                    try:
                        with redirect_stdout(io.StringIO()):
                            result = operation(candidate)
                        if result.get("reason") == "semantic_car_noop":
                            receipt = ValidationReceipt(
                                context_hash=self.context_hash,
                                candidate_hash=controller.state.current_generation,
                                schema_valid=True,
                                inputs_bound=True,
                                generation_valid=True,
                            )
                            self.check_snapshot(original_inputs)
                            controller.prepare((request_id,), receipt)
                            # No base write is required for this preview no-op.
                            controller.finish(controller.state.current_generation)
                            return result
                        with redirect_stdout(io.StringIO()):
                            self.validate_generation(candidate / ".refinement_preview", True)
                    except Exception:
                        controller.reject()
                        raise
                self.check_snapshot(original_inputs)
                return operation(self.bundle)
            finally:
                self.rebuilding = False

    def apply(self, operation, phases, *, grounding=False):
        """Validate in a copy; journal exact candidate before touching the live generation."""
        with self.edit() as controller:
            original_inputs = self.input_snapshot()
            with tempfile.TemporaryDirectory(prefix="policyproof-apply-preflight-") as temp:
                candidate = Path(temp) / "bundle"
                self._copy(candidate)
                try:
                    with redirect_stdout(io.StringIO()):
                        result = operation(candidate)
                    after = self.generation(candidate)
                    after_hash = self.digest(after)
                    if (
                        result.get("stage") == "no_refinement"
                        or result.get("stage") == "no_scenario_grounding"
                    ):
                        return result
                    with redirect_stdout(io.StringIO()):
                        self.validate_generation(candidate, False)
                except Exception:
                    controller.reject()
                    raise
            self.check_snapshot(original_inputs)
            request_phases = ("refine_scenario_grounding",) if grounding else tuple(phases)
            if "car" in phases:
                request_phases = (
                    "refine_car",
                )  # mandatory dependent rebuilds are this CAR attempt
            elif not grounding:
                request_phases = tuple(f"refine_{phase}" for phase in phases)
            # A completed CAR-preview no-op may still be archived by apply-all.
            if (
                after_hash == controller.state.current_generation
                and controller.state.stop_reason == Reason.NO_PROGRESS
            ):
                return operation(self.bundle)
            request_ids = tuple(self.request_for(controller, phase) for phase in request_phases)
            receipt = ValidationReceipt(
                context_hash=self.context_hash,
                candidate_hash=after_hash,
                schema_valid=True,
                inputs_bound=True,
                generation_valid=True,
            )
            controller.prepare(request_ids, receipt)
            # Persist the write-ahead record before the existing batch executor.
            self._write_journal(controller)
            self.check_snapshot(original_inputs)
            result = operation(self.bundle)
            controller.finish(self.digest(self.generation()))
            return result

    def _write_journal(self, controller):
        path = self.bundle / self.filename
        fd, temporary = tempfile.mkstemp(prefix=".controller-journal-", dir=self.bundle)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(controller.state.model_dump_json(indent=2) + "\n")
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def terminal(self, reason):
        with self.edit() as controller:
            controller.terminal(Reason(reason))

    @staticmethod
    @contextmanager
    def emission_guard():
        try:
            yield
        except RefinementStopped as exc:
            print(f"  Refinement controller stopped: {exc.reason.value}; no further pack issued.")
