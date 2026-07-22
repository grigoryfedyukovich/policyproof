from __future__ import annotations

import json
import multiprocessing as mp
import os
import signal
import time
import traceback
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel

from app.dsl.ast import Claim, PolicyModule
from app.llm.provider import ProviderResult, StructuredOutputProvider
from app.observability.telemetry import MetricRegistry, metric_registry
from app.verifier.models import VerificationResult

TModel = TypeVar("TModel", bound=BaseModel)


class IsolatedExecutionError(RuntimeError):
    pass


class IsolatedExecutionTimeout(IsolatedExecutionError):
    pass


@dataclass(frozen=True)
class IsolationLimits:
    wall_timeout_seconds: float = 10.0
    memory_limit_mb: int = 512
    cpu_limit_seconds: int = 8

    def __post_init__(self) -> None:
        if self.wall_timeout_seconds <= 0 or self.wall_timeout_seconds > 300:
            raise ValueError("wall_timeout_seconds must be in (0, 300]")
        if self.memory_limit_mb < 64 or self.memory_limit_mb > 16_384:
            raise ValueError("memory_limit_mb must be between 64 and 16384")
        if self.cpu_limit_seconds < 1 or self.cpu_limit_seconds > 300:
            raise ValueError("cpu_limit_seconds must be between 1 and 300")


def _apply_resource_limits(limits: IsolationLimits) -> None:
    if os.name != "posix":
        return
    try:
        import resource

        memory = limits.memory_limit_mb * 1024 * 1024
        # RLIMIT_AS is brittle for spawned Python processes because shared-library
        # mappings count against the virtual address space. RLIMIT_DATA bounds the
        # writable heap while remaining portable across common Linux containers.
        if hasattr(resource, "RLIMIT_DATA"):
            resource.setrlimit(resource.RLIMIT_DATA, (memory, memory))
        resource.setrlimit(
            resource.RLIMIT_CPU,
            (limits.cpu_limit_seconds, limits.cpu_limit_seconds + 1),
        )
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ImportError, OSError, ValueError):
        # Container or platform limits may forbid tightening one of these values.
        return


def _verification_child(
    connection: Any,
    module_json: str,
    claim_json: str,
    timeout_ms: int,
    high_assurance: bool,
    secondary_timeout_ms: int,
    limits: IsolationLimits,
) -> None:
    _apply_resource_limits(limits)
    try:
        from app.verifier.verification import verify_claim

        module = PolicyModule.model_validate_json(module_json)
        claim = Claim.model_validate_json(claim_json)
        result = verify_claim(
            module,
            claim,
            timeout_ms=timeout_ms,
            high_assurance=high_assurance,
            secondary_timeout_ms=secondary_timeout_ms,
        )
        connection.send(("ok", result.model_dump_json()))
    except BaseException as error:
        connection.send(
            (
                "error",
                json.dumps(
                    {
                        "type": type(error).__name__,
                        "message": str(error),
                        "traceback": traceback.format_exc(limit=20),
                    }
                ),
            )
        )
    finally:
        connection.close()


def _provider_child(
    connection: Any,
    provider: StructuredOutputProvider,
    schema: type[BaseModel],
    system_prompt: str,
    payload: dict[str, Any],
    limits: IsolationLimits,
) -> None:
    _apply_resource_limits(limits)
    try:
        result = provider.generate(
            schema=schema,
            system_prompt=system_prompt,
            payload=payload,
            max_output_tokens=2_000,
        )
        connection.send(
            (
                "ok",
                json.dumps(
                    {
                        "parsed": result.parsed.model_dump(mode="json"),
                        "provider": result.provider,
                        "model_name": result.model_name,
                        "response_id": result.response_id,
                        "request_id": result.request_id,
                        "usage": result.usage,
                        "metadata": result.metadata,
                    },
                    sort_keys=True,
                ),
            )
        )
    except BaseException as error:
        connection.send(
            (
                "error",
                json.dumps(
                    {
                        "type": type(error).__name__,
                        "message": str(error),
                        "traceback": traceback.format_exc(limit=20),
                    }
                ),
            )
        )
    finally:
        connection.close()


class IsolatedTaskRunner:
    """Runs solver and provider work in killable child processes.

    A timed-out task is terminated and joined before the method returns, preventing
    runaway solver or SDK calls from occupying an API worker indefinitely.
    """

    def __init__(
        self,
        *,
        limits: IsolationLimits | None = None,
        registry: MetricRegistry = metric_registry,
        start_method: str | None = None,
    ) -> None:
        self.limits = limits or IsolationLimits()
        self.registry = registry
        available = mp.get_all_start_methods()
        selected = start_method or ("spawn" if "spawn" in available else available[0])
        if selected not in available:
            raise ValueError(f"multiprocessing start method is unavailable: {selected}")
        self.context: Any = mp.get_context(selected)

    def _wait(self, process: mp.Process, receiver: Any, *, operation: str) -> tuple[str, str]:
        started = time.perf_counter()
        process.start()
        process.join(self.limits.wall_timeout_seconds)
        duration = time.perf_counter() - started
        if process.is_alive():
            process.terminate()
            process.join(2)
            if process.is_alive() and process.pid is not None and os.name == "posix":
                os.kill(process.pid, signal.SIGKILL)
                process.join(1)
            self.registry.increment(
                "policyproof_isolated_tasks",
                labels={"operation": operation, "result": "TIMEOUT"},
            )
            self.registry.observe(
                "policyproof_isolated_task_duration_seconds",
                duration,
                labels={"operation": operation, "result": "TIMEOUT"},
            )
            raise IsolatedExecutionTimeout(
                f"isolated {operation} exceeded {self.limits.wall_timeout_seconds:.3f}s"
            )
        if not receiver.poll():
            self.registry.increment(
                "policyproof_isolated_tasks",
                labels={"operation": operation, "result": "CRASH"},
            )
            raise IsolatedExecutionError(
                f"isolated {operation} exited with code {process.exitcode} without a response"
            )
        status, payload = receiver.recv()
        result_label = "OK" if status == "ok" else "ERROR"
        self.registry.increment(
            "policyproof_isolated_tasks",
            labels={"operation": operation, "result": result_label},
        )
        self.registry.observe(
            "policyproof_isolated_task_duration_seconds",
            duration,
            labels={"operation": operation, "result": result_label},
        )
        if status != "ok":
            details = json.loads(payload)
            raise IsolatedExecutionError(
                f"isolated {operation} failed: {details['type']}: {details['message']}"
            )
        return status, payload

    def verify_claim(
        self,
        module: PolicyModule,
        claim: Claim,
        *,
        timeout_ms: int = 2_000,
        high_assurance: bool = False,
        secondary_timeout_ms: int = 2_000,
    ) -> VerificationResult:
        receiver, sender = self.context.Pipe(duplex=False)
        process = self.context.Process(
            target=_verification_child,
            args=(
                sender,
                module.model_dump_json(),
                claim.model_dump_json(),
                timeout_ms,
                high_assurance,
                secondary_timeout_ms,
                self.limits,
            ),
            daemon=True,
        )
        try:
            _, payload = self._wait(process, receiver, operation="verification")
        finally:
            receiver.close()
        return VerificationResult.model_validate_json(payload)

    def provider_generate(
        self,
        provider: StructuredOutputProvider,
        *,
        schema: type[TModel],
        system_prompt: str,
        payload: dict[str, Any],
    ) -> ProviderResult[TModel]:
        receiver, sender = self.context.Pipe(duplex=False)
        process = self.context.Process(
            target=_provider_child,
            args=(sender, provider, schema, system_prompt, payload, self.limits),
            daemon=True,
        )
        try:
            _, raw = self._wait(process, receiver, operation="provider")
        finally:
            receiver.close()
        parsed = json.loads(raw)
        return ProviderResult(
            parsed=schema.model_validate(parsed["parsed"]),
            provider=parsed["provider"],
            model_name=parsed["model_name"],
            response_id=parsed["response_id"],
            request_id=parsed["request_id"],
            usage=parsed["usage"],
            metadata=parsed["metadata"],
        )
