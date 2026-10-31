"""Work-directory I/O: replay responses and emitted prompt packs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import bench_errors, llm_calls


def _load_replay_response(replay_dir: Path, trace_label: str) -> str:
    """Find and return the raw response content for one phase from --replay-dir.

    Two accepted file shapes, checked in this order:
      1. "*-{trace_label}-response.json" — the exact envelope _raw_call()
         writes under --trace-dir: {"call", "phase", "response_id",
         "raw_content"}. This means a PRIOR REAL RUN'S TRACE DIRECTORY can be
         passed straight to --replay-dir with zero conversion — record once,
         replay forever. If several match (e.g. two runs merged into one
         directory), the lexically-last "NN-" prefix wins.
      2. "{trace_label}.json" — a bare, hand-authored file containing just
         the response body itself (e.g. {"declarations": [...], "expr": ...}
         for an atom call, {"premise": ...} for the scenario call). This is
         the natural format to hand-write a hypothetical LLM answer in.

    Never falls back to a live call on a miss — replay is all-or-nothing so a
    run never silently mixes replayed and real responses. Exits with a clear
    error listing what phases the directory actually has instead.
    """
    enveloped = sorted(replay_dir.glob(f"*-{trace_label}-response.json"))
    if enveloped:
        raw = json.loads(enveloped[-1].read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "raw_content" in raw:
            return raw["raw_content"]
        return json.dumps(raw, ensure_ascii=False)

    bare = replay_dir / f"{trace_label}.json"
    if bare.exists():
        raw = json.loads(bare.read_text(encoding="utf-8"))
        # Tolerate someone hand-writing the enveloped shape too.
        if isinstance(raw, dict) and "raw_content" in raw and set(raw) <= {
            "call", "phase", "model", "response_id", "raw_content",
        }:
            return raw["raw_content"]
        return json.dumps(raw, ensure_ascii=False)

    available = sorted({
        p.name.split("-", 1)[1].removesuffix("-response.json")
        if p.name[:1].isdigit() else p.stem
        for p in replay_dir.glob("*.json")
    })
    raise bench_errors.BenchConfigError(
        f"ERROR: --replay-dir has no response for phase '{trace_label}'\n"
        f"  looked in:  {replay_dir}\n"
        f"  for:        *-{trace_label}-response.json  or  {trace_label}.json\n"
        f"  available:  {', '.join(available) if available else '(no .json files found)'}\n"
        "Replay mode requires a prerecorded response for every phase this run\n"
        "needs — it never silently falls back to a live LLM call."
    )


_EMIT_PLACEHOLDER = {
    "_fill_me": True,
    "_instruction": (
        "Paste the frontier-model JSON reply into raw_content (a string "
        "containing the JSON object), OR replace this whole file with the "
        "bare JSON object the model returned (e.g. {\"atoms\": [...]}). "
        "Then re-run the same arc_bench command with the same --work-dir."
    ),
    "raw_content": None,
}


def _work_response_path(work_dir: Path, trace_label: str) -> Path:
    return work_dir / f"{trace_label}.json"


def _work_prompt_path(work_dir: Path, trace_label: str) -> Path:
    return work_dir / f"{trace_label}.prompt.txt"


def _is_unfilled_placeholder(raw: object) -> bool:
    """True if the work-dir response file is still the emit template."""
    if not isinstance(raw, dict):
        return False
    if raw.get("_fill_me") is True:
        return True
    if "raw_content" in raw and raw.get("raw_content") in (None, "", {}):
        # Enveloped but empty body — still waiting for a model fill.
        if set(raw.keys()) <= {
            "call", "phase", "model", "response_id", "raw_content",
            "replayed", "_fill_me", "_instruction",
        }:
            return True
    return False


def _offline_stub_for_phase(trace_label: str) -> str | None:
    """No longer stubs audits as supported=true (that was a silent protocol change).

    Offline secondary hops are skipped via OfflineSecondarySkip in ``_raw_call``.
    """
    _ = trace_label
    return None


def _parse_json_text(text: str, *, path: str = "") -> Any:
    """json.loads, then fence/prose salvage via _extract_json_value."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        extracted = llm_calls._extract_json_value(text)
        if extracted is not None:
            return extracted
        where = f" ({path})" if path else ""
        raise bench_errors.BenchConfigError(
            f"ERROR: response is not valid JSON{where}. "
            "Strip markdown fences and save the JSON object only."
        )


def _read_json_maybe_fenced(path: Path) -> Any:
    return _parse_json_text(path.read_text(encoding="utf-8"), path=str(path))


def _try_load_work_response(work_dir: Path, trace_label: str) -> str | None:
    """Return response body if filled; None if missing or still a placeholder."""
    # Prefer same shapes as --replay-dir (enveloped NN-phase-response.json, bare phase.json)
    enveloped = sorted(work_dir.glob(f"*-{trace_label}-response.json"))
    if enveloped:
        raw = _read_json_maybe_fenced(enveloped[-1])
        if isinstance(raw, dict) and "raw_content" in raw:
            if _is_unfilled_placeholder(raw):
                return None
            body = raw["raw_content"]
            return body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        if _is_unfilled_placeholder(raw):
            return None
        return json.dumps(raw, ensure_ascii=False)

    bare = _work_response_path(work_dir, trace_label)
    if not bare.exists():
        return None
    raw = _read_json_maybe_fenced(bare)
    if _is_unfilled_placeholder(raw):
        return None
    if isinstance(raw, dict) and "raw_content" in raw and set(raw.keys()) <= {
        "call", "phase", "model", "response_id", "raw_content", "replayed",
        "_fill_me", "_instruction",
    }:
        body = raw["raw_content"]
        if body in (None, ""):
            return None
        return body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    return json.dumps(raw, ensure_ascii=False)


def _write_emit_pack(
    work_dir: Path,
    *,
    call_n: int,
    trace_label: str,
    model: str,
    system_prompt: str,
    user_payload: dict,
    combined: str,
    schema_name: str | None,
) -> Path:
    """Write human-readable prompt + machine request + empty response placeholder.

    Returns path to the response file the operator must fill.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    resp_path = _work_response_path(work_dir, trace_label)
    prompt_path = _work_prompt_path(work_dir, trace_label)
    req_path = work_dir / f"{call_n:02d}-{trace_label}-request.json"

    prompt_path.write_text(
        (
            f"# Phase: {trace_label}\n"
            f"# Model hint: {model} (use any frontier model; paste JSON only)\n"
            f"# Schema: {schema_name or 'json object'}\n"
            f"#\n"
            f"# Instructions: send EVERYTHING below the line to the model as the\n"
            f"# user message. Put the model's JSON reply into:\n"
            f"#   {resp_path.name}\n"
            f"# either as the whole file, or as the string value of raw_content.\n"
            f"{'=' * 72}\n\n"
            f"{combined}\n"
        ),
        encoding="utf-8",
    )
    req_path.write_text(
        json.dumps(
            {
                "call": call_n,
                "phase": trace_label,
                "model": model,
                "combined_message": combined,
                "user_payload": user_payload,
                "response_schema": schema_name,
                "system_prompt": system_prompt,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    if not resp_path.exists() or _is_unfilled_placeholder(
        json.loads(resp_path.read_text(encoding="utf-8"))
        if resp_path.exists() else _EMIT_PLACEHOLDER
    ):
        resp_path.write_text(
            json.dumps(_EMIT_PLACEHOLDER, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    status = work_dir / "STATUS.md"
    status.write_text(
        (
            f"# Staged run — waiting on LLM\n\n"
            f"- **phase:** `{trace_label}`\n"
            f"- **prompt (send to model):** `{prompt_path.name}`\n"
            f"- **response (fill this):** `{resp_path.name}`\n"
            f"- **machine request:** `{req_path.name}`\n\n"
            f"## What to do\n\n"
            f"1. Open `{prompt_path.name}` and copy everything below the `====` line.\n"
            f"2. Paste into a frontier model (Gemini / Claude / GPT).\n"
            f"3. Put the model's **JSON only** into `{resp_path.name}` "
            f"(replace the whole file, or set `raw_content` to that JSON string).\n"
            f"4. Re-run the **same** `arc_bench.py` command with the same `--work-dir`.\n"
            f"5. Repeat until the run finishes (SMT / verdict) or STATUS asks for the next phase.\n"
        ),
        encoding="utf-8",
    )
    return resp_path
