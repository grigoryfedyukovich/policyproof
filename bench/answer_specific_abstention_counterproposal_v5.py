"""Opt-in V5 primitive-witness gap review on the shared paired-review controller.

No copied reducer or new release path. V4 defaults and prior protocols are kept;
the trusted model/digest, or their explicit absence, are frozen in the V5 manifest.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bench import answer_specific_abstention_counterproposal_v4 as shared

PROTOCOL = shared.WITNESS_PROTOCOL
MAXIMUM_RESPONSES = shared.MAXIMUM_RESPONSES
advance = shared.advance
capture_reply = shared.capture_reply
record_failure = shared.record_failure
main = shared.main


def create_trial(
    root: Path,
    bundle: dict[str, Any],
    initial_raw: bytes,
    *,
    source_findings: list[dict[str, Any]],
    enabled: bool = False,
    initial_request: dict[str, Any] | None = None,
    source_observations: list[dict[str, Any]] | None = None,
    materiality_binding: tuple[dict[str, Any], str] | None = None,
) -> str:
    return shared.create_trial(
        root,
        bundle,
        initial_raw,
        source_findings=source_findings,
        enabled=enabled,
        initial_request=initial_request,
        source_observations=source_observations,
        use_primitive_witnesses=True,
        materiality_binding=materiality_binding,
    )


if __name__ == "__main__":
    main()
