"""Attach a route finding to an already collected answer on the same public input."""

from collections.abc import Mapping
from typing import Any

from bench.portfolio_direct_contract import bind_route_finding


def attach_route_finding(
    primary_inputs: Mapping[str, Any],
    primary_capture: Mapping[str, Any],
    route_inputs: Mapping[str, Any],
    route_capture: Mapping[str, Any],
) -> dict[str, Any]:
    """Preserve the earlier answer and adopt only an independently bound route field.

    Both captures must correspond to their respective inputs. Callers obtain
    those inputs and captures from their verified request and reply records.
    """
    if primary_inputs != route_inputs:
        raise ValueError("route annotation must use the same question, scenario and evidence as the answer")
    surface = primary_capture.get("surface")
    if primary_capture["status"] != "valid" or surface is None:
        return dict(primary_capture)
    finding = None
    receipt = route_capture.get("route_finding_status", "omitted")
    if route_capture["status"] != "valid":
        receipt = "route_capture_failed"
    elif receipt == "bound":
        finding = bind_route_finding(route_inputs, (route_capture.get("surface") or {}).get("route_finding"))
        if finding is None:
            receipt = "invalid"
    return dict(primary_capture, surface=surface | {"route_finding": finding}, route_finding_status=receipt)
