from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import math
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("policyproof.telemetry")

_request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "policyproof_request_id", default=None
)
_trace_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "policyproof_trace_id", default=None
)

_ALLOWED_LABELS = frozenset(
    {
        "method",
        "route",
        "status",
        "operation",
        "result",
        "provider",
        "worker",
        "tenant",
        "finding",
    }
)
_DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def set_request_context(*, request_id: str, trace_id: str | None = None) -> tuple[Any, Any]:
    return _request_id.set(request_id), _trace_id.set(trace_id or request_id)


def reset_request_context(tokens: tuple[Any, Any]) -> None:
    request_token, trace_token = tokens
    _request_id.reset(request_token)
    _trace_id.reset(trace_token)


def current_request_id() -> str | None:
    return _request_id.get()


def current_trace_id() -> str | None:
    return _trace_id.get()


def _normalize_labels(labels: Mapping[str, str] | None) -> tuple[tuple[str, str], ...]:
    if not labels:
        return ()
    unknown = set(labels) - _ALLOWED_LABELS
    if unknown:
        raise ValueError(f"unsupported metric labels: {sorted(unknown)}")
    normalized: list[tuple[str, str]] = []
    for key, value in labels.items():
        clean = str(value).strip()
        if len(clean) > 80:
            clean = clean[:77] + "..."
        normalized.append((key, clean))
    return tuple(sorted(normalized))


@dataclass
class HistogramState:
    buckets: tuple[float, ...]
    bucket_counts: list[int]
    count: int = 0
    total: float = 0.0


class MetricRegistry:
    """Thread-safe, dependency-free metrics registry with Prometheus exposition."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self._gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._histograms: dict[tuple[str, tuple[tuple[str, str], ...]], HistogramState] = {}

    def increment(
        self,
        name: str,
        amount: float = 1.0,
        *,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        if amount < 0 or not math.isfinite(amount):
            raise ValueError("counter increments must be finite and nonnegative")
        key = (name, _normalize_labels(labels))
        with self._lock:
            self._counters[key] += amount

    def set_gauge(
        self,
        name: str,
        value: float,
        *,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        if not math.isfinite(value):
            raise ValueError("gauge values must be finite")
        key = (name, _normalize_labels(labels))
        with self._lock:
            self._gauges[key] = value

    def observe(
        self,
        name: str,
        value: float,
        *,
        labels: Mapping[str, str] | None = None,
        buckets: tuple[float, ...] = _DEFAULT_BUCKETS,
    ) -> None:
        if value < 0 or not math.isfinite(value):
            raise ValueError("histogram observations must be finite and nonnegative")
        key = (name, _normalize_labels(labels))
        with self._lock:
            state = self._histograms.get(key)
            if state is None:
                state = HistogramState(
                    buckets=buckets,
                    bucket_counts=[0 for _ in buckets],
                )
                self._histograms[key] = state
            elif state.buckets != buckets:
                raise ValueError("histogram bucket configuration changed for existing series")
            state.count += 1
            state.total += value
            for index, boundary in enumerate(state.buckets):
                if value <= boundary:
                    state.bucket_counts[index] += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "counters": [
                    {"name": name, "labels": dict(labels), "value": value}
                    for (name, labels), value in sorted(self._counters.items())
                ],
                "gauges": [
                    {"name": name, "labels": dict(labels), "value": value}
                    for (name, labels), value in sorted(self._gauges.items())
                ],
                "histograms": [
                    {
                        "name": name,
                        "labels": dict(labels),
                        "count": state.count,
                        "sum": state.total,
                        "buckets": list(zip(state.buckets, state.bucket_counts, strict=True)),
                    }
                    for (name, labels), state in sorted(self._histograms.items())
                ],
            }

    def render_prometheus(self) -> str:
        def label_text(labels: tuple[tuple[str, str], ...]) -> str:
            if not labels:
                return ""
            values = ",".join(
                f'{key}="{value.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"'
                for key, value in labels
            )
            return "{" + values + "}"

        lines: list[str] = []
        with self._lock:
            for (name, labels), value in sorted(self._counters.items()):
                lines.append(f"{name}_total{label_text(labels)} {value:g}")
            for (name, labels), value in sorted(self._gauges.items()):
                lines.append(f"{name}{label_text(labels)} {value:g}")
            for (name, labels), state in sorted(self._histograms.items()):
                for boundary, count in zip(state.buckets, state.bucket_counts, strict=True):
                    bucket_labels = tuple((*labels, ("le", f"{boundary:g}")))
                    # Prometheus' synthetic `le` label is intentionally emitted here.
                    values = ",".join(f'{key}="{value}"' for key, value in sorted(bucket_labels))
                    lines.append(f"{name}_bucket{{{values}}} {count}")
                inf_labels = tuple((*labels, ("le", "+Inf")))
                values = ",".join(f'{key}="{value}"' for key, value in sorted(inf_labels))
                lines.append(f"{name}_bucket{{{values}}} {state.count}")
                lines.append(f"{name}_count{label_text(labels)} {state.count}")
                lines.append(f"{name}_sum{label_text(labels)} {state.total:g}")
        return "\n".join(lines) + ("\n" if lines else "")

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._gauges.clear()
            self._histograms.clear()


metric_registry = MetricRegistry()


@dataclass
class TelemetrySpan:
    operation: str
    attributes: dict[str, str] = field(default_factory=dict)
    registry: MetricRegistry = metric_registry
    started_at: float = field(default_factory=time.perf_counter)
    span_id: str = field(default_factory=lambda: f"span_{uuid.uuid4().hex}")
    status: str = "OK"
    error_type: str | None = None

    def finish(self) -> None:
        duration = time.perf_counter() - self.started_at
        labels = {"operation": self.operation, "result": self.status}
        self.registry.increment("policyproof_operations", labels=labels)
        self.registry.observe("policyproof_operation_duration_seconds", duration, labels=labels)
        payload = {
            "event": "operation_completed",
            "operation": self.operation,
            "status": self.status,
            "duration_seconds": round(duration, 6),
            "request_id": current_request_id(),
            "trace_id": current_trace_id(),
            "span_id": self.span_id,
            "error_type": self.error_type,
            **self.attributes,
        }
        logger.info(json.dumps(payload, sort_keys=True))


@contextlib.contextmanager
def telemetry_span(
    operation: str,
    *,
    attributes: Mapping[str, str] | None = None,
    registry: MetricRegistry = metric_registry,
) -> Iterator[TelemetrySpan]:
    span = TelemetrySpan(operation=operation, attributes=dict(attributes or {}), registry=registry)
    try:
        yield span
    except Exception as error:
        span.status = "ERROR"
        span.error_type = type(error).__name__
        raise
    finally:
        span.finish()
