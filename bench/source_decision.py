#!/usr/bin/env python3
"""Experimental source-to-decision harness; no benchmark labels enter translation."""

# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[1] / "backend"),
]

from app.translation import construct_review, construct_service, route_service
from app.translation.decision import PublicInput, decide, fingerprint
from app.translation.decision_service import request_for, run_live, validate_response


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_public_corpus(base: Path, split: str) -> list[dict]:
    """Project public inputs before entering the translation path."""
    documents = json.loads((base / "documents.json").read_text(encoding="utf-8"))
    sources = {d["url"]: "\n".join(d["contents"]) for d in documents}
    items = json.loads((base / f"{split}.json").read_text(encoding="utf-8"))
    return [
        {
            "id": row["id"],
            "policy_text": sources[row["url"]],
            "question": row["question"],
            "scenario": row["scenario"],
        }
        for row in items
    ]


def consume_phases(public: PublicInput, folder: Path, *, prepare: bool) -> dict:
    accepted = {}
    receipts = []
    for phase in ("goal", "policy", "scenario"):
        request = request_for(phase, public, accepted.get("goal"), accepted.get("policy"))
        path = folder / f"{phase}.request.json"
        if path.exists():
            if json.loads(path.read_text(encoding="utf-8")) != request:
                raise ValueError(f"stale {phase} request: use a new output directory")
        elif prepare:
            write_json(path, request)
            (folder / f"{phase}.prompt.txt").write_text(
                request["prompt"]
                + "\nINPUT:\n"
                + json.dumps(request["payload"], ensure_ascii=False, indent=2)
                + "\nJSON SCHEMA:\n"
                + json.dumps(request["schema"], indent=2)
                + "\n",
                encoding="utf-8",
            )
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
        if not all(
            isinstance(receipt.get(k), str) and receipt[k].strip() for k in ("model", "provider")
        ):
            raise ValueError("record actual filling model and provider, not the intended model")
        accepted[phase] = validate_response(
            phase, public, receipt["response"], accepted.get("goal"), accepted.get("policy")
        )
        canonical = accepted[phase].model_dump(mode="json")
        if canonical != receipt["response"]:
            receipt = {
                **receipt,
                "accepted_response": canonical,
                "alignment": "unique_exact_quote_offsets",
            }
        receipts.append(receipt)
    return {
        **decide(public, accepted["goal"], accepted["policy"], accepted["scenario"]),
        "status": "completed",
        "receipts": receipts,
    }


def consume_route_phases(
    public: PublicInput,
    folder: Path,
    *,
    prepare: bool,
    answer_mode="conditional",
    service=route_service,
) -> dict:
    """One bound support review before scenario; old receipt protocols stay distinct."""
    accepted = {}
    receipts = []

    def consume(phase, name, request):
        path = folder / f"{name}.request.json"
        if path.exists():
            if json.loads(path.read_text(encoding="utf-8")) != request:
                raise ValueError(f"stale {name} request: use a new output directory")
        elif prepare:
            write_json(path, request)
            (folder / f"{name}.prompt.txt").write_text(
                request["prompt"]
                + "\nINPUT:\n"
                + json.dumps(request["payload"], ensure_ascii=False, indent=2)
                + "\nJSON SCHEMA:\n"
                + json.dumps(request["schema"], indent=2)
                + "\n",
                encoding="utf-8",
            )
        else:
            raise ValueError(f"missing bound {name} request")
        response_path = folder / f"{name}.response.json"
        if not response_path.exists():
            if prepare:
                return None
            raise ValueError(f"missing {name} response")
        receipt = json.loads(response_path.read_text(encoding="utf-8"))
        if receipt.get("request_sha256") != request["request_sha256"]:
            raise ValueError(f"stale {name} response")
        if not all(
            isinstance(receipt.get(k), str) and receipt[k].strip() for k in ("model", "provider")
        ):
            raise ValueError("record actual filling model and provider")
        value = service.validate_response(
            phase,
            public,
            receipt["response"],
            accepted.get("goal"),
            accepted.get("policy"),
            answer_mode=answer_mode,
        )
        receipts.append(
            {
                **receipt,
                "phase": phase,
                "accepted": True,
                "accepted_response": value.model_dump(mode="json"),
            }
        )
        return value

    for phase in ("goal", "policy", "scenario"):
        request = service.request_for(
            phase, public, accepted.get("goal"), accepted.get("policy"), answer_mode=answer_mode
        )
        value = consume(phase, phase, request)
        if value is None:
            return {
                "status": "awaiting_" + phase,
                "protocol": service.PROTOCOL,
                "request_sha256": request["request_sha256"],
            }
        accepted[phase] = value
        if phase == "policy":
            preflight = service.support_preflight(public, accepted["goal"], value)
            if not preflight["ready_for_scenario"]:
                if preflight["next_owner"] != "policy":
                    return service.review_result(preflight, receipts)
                request = service.request_for(
                    "policy", public, accepted["goal"], value, repair_focus=preflight
                )
                repaired = consume("policy", "policy.review", request)
                if repaired is None:
                    return {
                        "status": "awaiting_policy_review",
                        "protocol": service.PROTOCOL,
                        "request_sha256": request["request_sha256"],
                        "proof_support": preflight,
                    }
                accepted["policy"] = repaired
                next_preflight = service.support_preflight(public, accepted["goal"], repaired)
                if not next_preflight["ready_for_scenario"]:
                    return service.review_result(
                        next_preflight,
                        receipts,
                        no_progress=service.route_semantic_hash(public, accepted["goal"], repaired)
                        == service.route_semantic_hash(public, accepted["goal"], value),
                    )
    return {
        **service.decide_routes(public, accepted["goal"], accepted["policy"], accepted["scenario"]),
        "status": "completed",
        "receipts": receipts,
    }


def consume_reviewed_phases(public, folder, *, prepare, answer_mode="conditional"):
    def take(name, request):
        path = folder / (name + ".request.json")
        if path.exists() and json.loads(path.read_text()) != request:
            raise ValueError("stale reviewed dependency; use a new output directory")
        if not path.exists():
            if not prepare:
                raise ValueError("missing reviewed dependency request")
            write_json(path, request)
            (folder / (name + ".prompt.txt")).write_text(
                request["prompt"]
                + "\nINPUT:\n"
                + json.dumps(request["payload"], ensure_ascii=False, indent=2)
                + "\nJSON SCHEMA:\n"
                + json.dumps(request["schema"], indent=2)
                + "\n"
            )
        response = folder / (name + ".response.json")
        if not response.exists():
            if prepare:
                return None
            raise ValueError("missing reviewed dependency response")
        return json.loads(response.read_text())

    return construct_review.run_reviewed(public, take, answer_mode=answer_mode)


def consume_obligations(parsed, args, parser):
    from app.translation import clause_plan_service, source_program_service

    from bench import obligation_measurement as controller

    engine = {
        "plans": clause_plan_service,
        "programs": source_program_service,
        "obligations": controller.service,
    }[args.protocol]

    requested = [{"id": item, **public.model_dump(mode="json")} for item, public in parsed]
    try:
        if not (args.out / "run.json").exists():
            controller.prepare_public(
                requested,
                args.out,
                answer_mode=args.answer_mode,
                max_output_tokens=args.max_output_tokens,
                engine=engine,
            )
        manifest = controller.verify(args.out)
        actual = [
            {k: row[k] for k in ["id", "policy_text", "question", "scenario"]}
            for row in controller.read(args.out / "public.json")
        ]
        if (
            actual != requested
            or manifest["answer_mode"] != args.answer_mode
            or manifest["max_output_tokens"] != args.max_output_tokens
            or manifest["source_protocol"] != engine.PROTOCOL
        ):
            parser.error(
                "changed public inputs or translation contract; use a new output directory"
            )
        if args.archive:
            controller.import_replies(args.out, args.archive)
        provider = settings = None
        if args.action == "live" and not (args.out / "decision-freeze.json").exists():
            provider, settings = controller.m.paired.live_provider()
        rows = controller.advance(args.out, provider, settings)
        current = controller.frontier(args.out)
        archive = None
        if current["tasks"]:
            archive = args.out / "tasks" / (fingerprint(current) + ".zip")
            if not archive.exists():
                controller.export(args.out, archive)
        errors = sum(row["status"] == "error" for row in rows)
        write_json(args.out / "results.json", {"items": len(rows), "errors": errors, "rows": rows})
        print(
            json.dumps(
                {
                    "items": len(rows),
                    "errors": errors,
                    "pending_tasks": len(current["tasks"]),
                    "task_archive": str(archive) if archive else None,
                    "answers": {
                        a: sum(r["status"] == "completed" and r["answer"] == a for r in rows)
                        for a in ["yes", "no", "conditional", "abstain"]
                    },
                }
            )
        )
        return int(errors > 0)
    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as error:
        parser.error(str(error))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--input",
        type=Path,
        help="JSON object or list: id, policy_text, question, scenario; labels forbidden",
    )
    source.add_argument(
        "--base", type=Path, help="ConditionalQA directory; labels are excluded from translation"
    )
    parser.add_argument("--split", choices=("dev", "train", "test"), default="dev")
    parser.add_argument(
        "--item", action="append", help="Optional item id, repeatable; default is all public inputs"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--action", choices=("prepare", "consume", "live"), required=True)
    parser.add_argument(
        "--protocol",
        choices=(
            "programs",
            "plans",
            "obligations",
            "constructs-reviewed",
            "constructs",
            "routes",
            "legacy",
        ),
        default="plans",
        help="Source-wide obligations followed by complete assembly; explicit older modes retain their contracts",
    )
    parser.add_argument(
        "--archive", type=Path, help="Returned obligations filling ZIP; import before advancing"
    )
    parser.add_argument("--max-output-tokens", type=int, default=24000)
    parser.add_argument(
        "--answer-mode",
        choices=("conditional", "determinate"),
        default="conditional",
        help="Caller output contract for routes; unknown facts become conditions by default",
    )
    args = parser.parse_args()
    raw = (
        load_public_corpus(args.base, args.split)
        if args.base
        else json.loads(args.input.read_text(encoding="utf-8"))
    )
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
        parsed.append(
            (item, PublicInput.model_validate({k: v for k, v in row.items() if k != "id"}))
        )
    if args.protocol in {"obligations", "plans", "programs"}:
        return consume_obligations(parsed, args, parser)
    if args.archive:
        parser.error("--archive belongs to the obligations protocol")
    if (args.out / "run.json").exists():
        bound = json.loads((args.out / "run.json").read_text())
        if bound.get("source_protocol") in {
            "source-obligations-v1",
            "clause-plans-v1",
            "source-programs-v1",
        }:
            parser.error("an obligations run cannot be consumed by another protocol")
    provider = None
    if args.action == "live":
        from app.llm.openai_provider import create_structured_output_provider_from_env

        provider = create_structured_output_provider_from_env()
        if provider is None:
            parser.error(
                "no enabled provider; configure POLICYPROOF_LLM_PROVIDER and its credentials"
            )
    args.out.mkdir(parents=True, exist_ok=True)
    # Fail before making any model calls if public inputs changed.
    for item, public in parsed:
        folder = args.out / item
        bound = folder / "input.json"
        if (
            bound.exists()
            and PublicInput.model_validate_json(bound.read_text(encoding="utf-8")) != public
        ):
            parser.error(f"changed input for {item}; use a new output directory")
        if args.action == "live" and folder.exists():
            parser.error(f"live output already exists for {item}; use a new output directory")
        if (
            args.protocol != "constructs-reviewed"
            and (folder / "translation-contract.json").exists()
        ):
            parser.error(f"reviewed output for {item} cannot be consumed by an unreviewed protocol")
        if args.protocol == "constructs-reviewed":
            config = {"protocol": construct_review.PROTOCOL, "answer_mode": args.answer_mode}
            path = folder / "translation-contract.json"
            if path.exists() and json.loads(path.read_text()) != config:
                parser.error(f"changed translation contract for {item}; use a new output directory")
            old_result = folder / "result.json"
            if not path.exists() and old_result.exists():
                parser.error(f"reviewed translation for {item} requires a new output directory")
    results = []
    errors = 0
    for item, public in parsed:
        folder = args.out / item
        folder.mkdir(exist_ok=True)
        if not (folder / "input.json").exists():
            write_json(folder / "input.json", public.model_dump(mode="json"))
        if (
            args.protocol == "constructs-reviewed"
            and not (folder / "translation-contract.json").exists()
        ):
            write_json(
                folder / "translation-contract.json",
                {"protocol": construct_review.PROTOCOL, "answer_mode": args.answer_mode},
            )
        try:
            if args.protocol == "constructs-reviewed":
                result = (
                    construct_review.run_live(public, provider, answer_mode=args.answer_mode)
                    if provider
                    else consume_reviewed_phases(
                        public,
                        folder,
                        prepare=args.action == "prepare",
                        answer_mode=args.answer_mode,
                    )
                )
                if result.get("status") == "error":
                    result["status"] = "translation_invalid"
            else:
                adapter = construct_service if args.protocol == "constructs" else route_service
                service = adapter.run_live if args.protocol != "legacy" else run_live
                consumer = consume_route_phases if args.protocol != "legacy" else consume_phases
                options = {"answer_mode": args.answer_mode} if args.protocol != "legacy" else {}
                result = (
                    service(public, provider, **options)
                    if provider
                    else consumer(
                        public,
                        folder,
                        prepare=args.action == "prepare",
                        **options,
                        **({"service": adapter} if args.protocol != "legacy" else {}),
                    )
                )
        except (ValueError, OSError, KeyError) as error:
            result = {"answer": "abstain", "status": "translation_invalid", "error": str(error)}
        if result.get("status") == "translation_invalid":
            errors += 1
        result.update(id=item, input_sha256=fingerprint(public))
        write_json(folder / "result.json", result)
        results.append(
            {k: v for k, v in result.items() if k not in ("module", "claim", "receipts")}
        )
    write_json(
        args.out / "results.json", {"items": len(results), "errors": errors, "rows": results}
    )
    print(
        json.dumps(
            {
                "items": len(results),
                "errors": errors,
                "answers": {
                    a: sum(r.get("answer") == a for r in results)
                    for a in ("yes", "no", "conditional", "abstain")
                },
            }
        )
    )
    return int(errors > 0)


if __name__ == "__main__":
    raise SystemExit(main())
