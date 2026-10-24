#!/usr/bin/env python3
"""Experimental question-first harness; no benchmark labels enter translation."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.translation.decision import PublicInput, decide, fingerprint
from app.translation.decision_service import request_for, run_live, validate_response


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_public_corpus(base: Path, split: str) -> list[dict]:
    """Project public inputs before entering the translation path."""
    documents = json.loads((base / "documents.json").read_text(encoding="utf-8"))
    sources = {d["url"]: "\n".join(d["contents"]) for d in documents}
    items = json.loads((base / f"{split}.json").read_text(encoding="utf-8"))
    return [{"id": row["id"], "policy_text": sources[row["url"]],
             "question": row["question"], "scenario": row["scenario"]} for row in items]


def consume_phases(public: PublicInput, folder: Path, *, prepare: bool) -> dict:
    accepted = {}; receipts = []
    for phase in ("goal", "policy", "scenario"):
        request = request_for(phase, public, accepted.get("goal"), accepted.get("policy"))
        path = folder / f"{phase}.request.json"
        if path.exists():
            if json.loads(path.read_text(encoding="utf-8")) != request:
                raise ValueError(f"stale {phase} request: use a new output directory")
        elif prepare:
            write_json(path, request)
            (folder / f"{phase}.prompt.txt").write_text(
                request["prompt"] + "\nINPUT:\n" + json.dumps(request["payload"], ensure_ascii=False, indent=2)
                + "\nJSON SCHEMA:\n" + json.dumps(request["schema"], indent=2) + "\n", encoding="utf-8")
        else:
            raise ValueError(f"missing bound {phase} request")
        response_path = folder / f"{phase}.response.json"
        if not response_path.exists():
            if prepare:
                return {"status": "awaiting_" + phase, "request_sha256": request["request_sha256"]}
            raise ValueError(f"missing {phase} response")
        receipt = json.loads(response_path.read_text(encoding="utf-8"))
        if receipt.get("request_sha256") != request["request_sha256"]:
            raise ValueError(f"stale {phase} response")
        if not all(isinstance(receipt.get(k), str) and receipt[k].strip() for k in ("model", "provider")):
            raise ValueError("record actual filling model and provider, not the intended model")
        accepted[phase] = validate_response(phase, public, receipt["response"],
                                           accepted.get("goal"), accepted.get("policy"))
        canonical = accepted[phase].model_dump(mode="json")
        if canonical != receipt["response"]:
            receipt = {**receipt, "accepted_response": canonical,
                       "alignment": "unique_exact_quote_offsets"}
        receipts.append(receipt)
    return {**decide(public, accepted["goal"], accepted["policy"], accepted["scenario"]),
            "status": "completed", "receipts": receipts}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path,
                        help="JSON object or list: id, policy_text, question, scenario; labels forbidden")
    source.add_argument("--base", type=Path, help="ConditionalQA directory; labels are excluded from translation")
    parser.add_argument("--split", choices=("dev", "train", "test"), default="dev")
    parser.add_argument("--item", action="append", help="Optional item id, repeatable; default is all public inputs")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--action", choices=("prepare", "consume", "live"), required=True)
    args = parser.parse_args()
    raw = (load_public_corpus(args.base, args.split) if args.base else
           json.loads(args.input.read_text(encoding="utf-8")))
    rows = raw if isinstance(raw, list) else [raw]
    if args.item:
        selected = set(args.item)
        rows = [r for r in rows if r.get("id") in selected]
        if {r["id"] for r in rows} != selected:
            parser.error("requested item ids were not found")
    if not rows:
        parser.error("input cohort is empty")
    parsed = []
    seen = set()
    for i, row in enumerate(rows):
        if set(row) - {"id", "policy_text", "question", "scenario"}:
            parser.error("input contains fields outside the public translation contract")
        item = row.get("id", f"item-{i}")
        if not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", item) or item in seen:
            parser.error("item ids must be unique safe path components")
        seen.add(item)
        parsed.append((item, PublicInput.model_validate({k: v for k, v in row.items() if k != "id"})))
    provider = None
    if args.action == "live":
        from app.llm.openai_provider import create_structured_output_provider_from_env
        provider = create_structured_output_provider_from_env()
        if provider is None:
            parser.error("no enabled provider; configure POLICYPROOF_LLM_PROVIDER and its credentials")
    args.out.mkdir(parents=True, exist_ok=True)
    # Fail before making any model calls if public inputs changed.
    for item, public in parsed:
        folder = args.out / item
        bound = folder / "input.json"
        if bound.exists() and PublicInput.model_validate_json(bound.read_text(encoding="utf-8")) != public:
            parser.error(f"changed input for {item}; use a new output directory")
        if args.action == "live" and folder.exists():
            parser.error(f"live output already exists for {item}; use a new output directory")
    results = []; errors = 0
    for item, public in parsed:
        folder = args.out / item
        folder.mkdir(exist_ok=True)
        if not (folder / "input.json").exists():
            write_json(folder / "input.json", public.model_dump(mode="json"))
        try:
            result = (run_live(public, provider) if provider else
                      consume_phases(public, folder, prepare=args.action == "prepare"))
        except (ValueError, OSError, KeyError) as error:
            result = {"answer": "abstain", "status": "translation_invalid", "error": str(error)}
        if result.get("status") == "translation_invalid":
            errors += 1
        result.update(id=item, input_sha256=fingerprint(public))
        write_json(folder / "result.json", result)
        results.append({k: v for k, v in result.items() if k not in ("module", "claim", "receipts")})
    write_json(args.out / "results.json", {"items": len(results), "errors": errors, "rows": results})
    print(json.dumps({"items": len(results), "errors": errors,
                      "answers": {a: sum(r.get("answer") == a for r in results)
                                  for a in ("yes", "no", "abstain")}}))
    return int(errors > 0)


if __name__ == "__main__":
    raise SystemExit(main())
