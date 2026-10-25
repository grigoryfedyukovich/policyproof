"""Preserve ConditionalQA branches and define a strict binary scoring subset.

Annotations belong to the evaluator. The public projection deliberately omits
answers, conditions, evidence annotations, answerability flags and track names.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


class DatasetContractError(ValueError):
    """The input cannot support the claimed evaluation contract."""


def annotations(row: dict[str, Any]) -> dict[str, Any]:
    item = row.get("id", "<unknown>")
    if type(row.get("not_answerable")) is not bool:
        raise DatasetContractError(
            f"{item}: original boolean not_answerable field required; lossy projections are not evaluation data"
        )
    answers = row.get("answers")
    if not isinstance(answers, list):
        raise DatasetContractError(f"{item}: original answer branches required")
    if row["not_answerable"]:
        if answers:
            raise DatasetContractError(f"{item}: unanswerable item must have no answer branches")
    elif not answers:
        raise DatasetContractError(f"{item}: answerable item needs at least one branch")
    for branch in answers:
        if not isinstance(branch, list) or len(branch) != 2:
            raise DatasetContractError(
                f"{item}: each original branch must be [answer, conditions]; flattened answers cannot be scored"
            )
        answer, conditions = branch
        if not isinstance(answer, str) or not answer.strip():
            raise DatasetContractError(f"{item}: branch answer must be nonempty text")
        if not isinstance(conditions, list) or any(
            not isinstance(c, str) or not c.strip() for c in conditions
        ):
            raise DatasetContractError(f"{item}: branch conditions must be a list of source text")
    # Preserve original branch order/text, all conditions and optional evidence.
    result = {"not_answerable": row["not_answerable"], "answers": answers}
    if "evidences" in row:
        result["evidences"] = row["evidences"]
    return json.loads(json.dumps(result, ensure_ascii=False))


def track(row: dict[str, Any]) -> str:
    annotation = annotations(row)
    if annotation["not_answerable"]:
        return "unanswerable"
    branches = annotation["answers"]
    binary = all(a.strip().lower() in {"yes", "no"} for a, _ in branches)
    if binary and len(branches) == 1 and not branches[0][1]:
        return "unconditional_binary"
    if binary:
        return "conditional_binary"
    return "other_answer_types"


def unconditional_binary_label(row: dict[str, Any]) -> str:
    if track(row) != "unconditional_binary":
        raise DatasetContractError(
            f"{row.get('id', '<unknown>')}: binary entailment scoring requires one unconditional yes/no branch; preserve conditional/multiple answers in their own track"
        )
    return annotations(row)["answers"][0][0].strip().lower()


def project(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(rows, list) or not rows:
        raise DatasetContractError("nonempty original corpus list required")
    public, evaluation, tracks = (
        [],
        {},
        {
            k: []
            for k in (
                "unconditional_binary",
                "conditional_binary",
                "unanswerable",
                "other_answer_types",
            )
        },
    )
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("id"), str)
            or not row["id"]
            or row["id"] in evaluation
        ):
            raise DatasetContractError("unique nonempty item ids required")
        if any(not isinstance(row.get(k), str) for k in ("url", "question", "scenario")):
            raise DatasetContractError(f"{row['id']}: public url/question/scenario text required")
        evaluation[row["id"]] = annotations(row)
        tracks[track(row)].append(row["id"])
        public.append({k: row[k] for k in ("id", "url", "scenario", "question")})
    return {"public": public, "evaluation": evaluation, "tracks": tracks}


def export(input_path: Path, out: Path) -> dict[str, Any]:
    if out.exists():
        raise DatasetContractError("choose a new output directory")
    raw = input_path.read_bytes()
    result = project(json.loads(raw))  # Validate the whole corpus before writes.
    out.mkdir(parents=True)
    files = {
        "public.json": result["public"],
        "evaluation/annotations.json": result["evaluation"],
        "evaluation/tracks.json": result["tracks"],
    }
    hashes = {}
    for name, value in files.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {
        "protocol": "conditionalqa-lossless-v1",
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "files": hashes,
        "counts": {k: len(v) for k, v in result["tracks"].items()},
        "generation_input": "public.json",
        "evaluation_only": ["evaluation/annotations.json", "evaluation/tracks.json"],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(export(args.input, args.out), indent=2))
    except (DatasetContractError, json.JSONDecodeError) as error:
        parser.exit(2, str(error) + "\n")


if __name__ == "__main__":
    main()
