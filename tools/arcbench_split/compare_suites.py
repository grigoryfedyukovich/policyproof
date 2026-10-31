"""Compare pytest JUnit evidence without losing failed or uncollected tests.

Every original (classname, name) identity must occur exactly once in both
reports with the same status and normalized terminal failure/skip cause. New
passing cases are allowed; new skipped cases require --allow-new-skips. Empty
reports, duplicate identities, contradictory results, and inconsistent declared
counts are rejected. This compares recorded executions, not test source bodies.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

STATUSES = {"failure": "failed", "error": "error", "skipped": "skipped"}


def _identity(key: tuple[str, str]) -> dict[str, str]:
    return {"classname": key[0], "name": key[1]}


def _normalize(text: str, checkout: str | None) -> str:
    if checkout:
        text = text.replace(str(Path(checkout).resolve()), "<ROOT>")
    # Only the per-run prefix changes; preserve the test directory and filename.
    text = re.sub(r"/tmp/pytest-of-[^/\s'\"]+/pytest-\d+", "<PYTEST_TMP>", text)
    return text.strip()


def _cause(result: ET.Element, checkout: str | None) -> dict[str, str]:
    message = result.get("message", "")
    kind = result.get("type", "")
    # pytest's final E-line retains the terminal exception, without frame paths,
    # source line numbers, locals, and other effects of physically moving code.
    terminal = re.findall(r"^E\s+([A-Za-z_][\w.]*):\s*(.*)$", result.text or "", re.MULTILINE)
    if result.tag != "skipped" and terminal:
        kind, message = terminal[-1]
    return {"type": kind, "message": _normalize(message, checkout)}


def read_report(path: Path, checkout: str | None = None) -> dict:
    data = path.read_bytes()
    root = ET.fromstring(data)
    issues = []
    if root.tag not in {"testsuite", "testsuites"}:
        issues.append({"kind": "unexpected_root", "tag": root.tag})
    cases = {}
    occurrences: Counter = Counter()
    statuses: Counter = Counter()
    nodes = list(root.iter("testcase"))
    if not nodes:
        issues.append({"kind": "empty_report"})
    for node in nodes:
        key = (node.get("classname", ""), node.get("name", ""))
        occurrences[key] += 1
        if not key[1]:
            issues.append({"kind": "missing_test_name", **_identity(key)})
        results = [child for child in node if child.tag in STATUSES]
        if len(results) > 1:
            issues.append({"kind": "multiple_results", **_identity(key),
                           "results": [child.tag for child in results]})
        result = results[0] if results else None
        status = STATUSES[result.tag] if result is not None else "passed"
        statuses[status] += 1
        cases.setdefault(key, {"status": status,
                               "cause": _cause(result, checkout) if result is not None else None})
    for key, count in sorted(occurrences.items()):
        if count > 1:
            issues.append({"kind": "duplicate_identity", **_identity(key), "occurrences": count})
    # pytest supplies these totals. Validate them so a structurally valid but
    # incomplete XML file cannot silently become successful evidence.
    for suite in root.iter():
        if suite.tag not in {"testsuite", "testsuites"}:
            continue
        descendants = list(suite.iter("testcase"))
        actual = {"tests": len(descendants)}
        for attribute, tag in (("failures", "failure"), ("errors", "error"), ("skipped", "skipped")):
            actual[attribute] = sum(any(child.tag == tag for child in node) for node in descendants)
        for attribute, count in actual.items():
            declared = suite.get(attribute)
            if declared is None:
                continue
            if not declared.isdigit() or int(declared) != count:
                issues.append({"kind": "declared_count_mismatch", "suite": suite.get("name", ""),
                               "attribute": attribute, "declared": declared, "observed": count})
    return {"path": str(path.resolve()), "sha256": hashlib.sha256(data).hexdigest(),
            "testcases": len(nodes), "unique_identities": len(cases),
            "statuses": {status: statuses[status] for status in ("passed", "failed", "error", "skipped")},
            "cases": cases, "issues": issues}


def compare_reports(original: dict, new: dict, *, allow_new_skips: bool = False) -> dict:
    before, after = original["cases"], new["cases"]
    missing = [_identity(key) for key in sorted(before.keys() - after.keys())]
    added = [{**_identity(key), **after[key]} for key in sorted(after.keys() - before.keys())]
    status_changes = []
    cause_changes = []
    for key in sorted(before.keys() & after.keys()):
        left, right = before[key], after[key]
        if left["status"] != right["status"]:
            status_changes.append({**_identity(key), "original": left["status"], "new": right["status"]})
        elif left["cause"] != right["cause"]:
            cause_changes.append({**_identity(key), "status": left["status"],
                                  "original": left["cause"], "new": right["cause"]})
    allowed = {"passed", "skipped"} if allow_new_skips else {"passed"}
    invalid_additions = [case for case in added if case["status"] not in allowed]
    invalid_evidence = bool(original["issues"] or new["issues"])
    same_statuses = not (missing or status_changes or invalid_evidence)
    equivalent = same_statuses and not (cause_changes or invalid_additions)
    return {
        "equivalent": equivalent,
        "original_statuses_preserved": same_statuses,
        "original_causes_preserved": same_statuses and not cause_changes,
        "allowed_new_statuses": sorted(allowed),
        "identity_fields": ["classname", "name"],
        "matched_original_cases": len(before.keys() & after.keys()),
        "original": {key: value for key, value in original.items() if key != "cases"},
        "new": {key: value for key, value in new.items() if key != "cases"},
        "missing_original_cases": missing,
        "status_changes": status_changes,
        "cause_changes": cause_changes,
        "added_cases": added,
        "invalid_added_cases": invalid_additions,
        "original_nonpasses": [{**_identity(key), **value} for key, value in sorted(before.items())
                               if value["status"] != "passed"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path, help="baseline pytest JUnit XML")
    parser.add_argument("new", type=Path, help="refactored pytest JUnit XML")
    parser.add_argument("--output", type=Path, help="write the comparison JSON here")
    parser.add_argument("--original-root", help="normalize this checkout prefix in original failure causes")
    parser.add_argument("--new-root", help="normalize this checkout prefix in new failure causes")
    parser.add_argument("--allow-new-skips", action="store_true", help="explicitly permit additional skipped tests")
    args = parser.parse_args(argv)
    if args.output and args.output.resolve() in {args.original.resolve(), args.new.resolve()}:
        parser.error("--output must not overwrite either input XML report")
    try:
        original = read_report(args.original, args.original_root)
        new = read_report(args.new, args.new_root)
        report = compare_reports(original, new, allow_new_skips=args.allow_new_skips)
        report["normalization"] = {"original_root": args.original_root, "new_root": args.new_root,
                                   "pytest_temporary_run_prefix": True,
                                   "failure_causes": "terminal pytest E-line, or result message"}
        exit_code = 0 if report["equivalent"] else (2 if original["issues"] or new["issues"] else 1)
    except (OSError, ET.ParseError) as error:
        report = {"equivalent": False, "input_error": f"{type(error).__name__}: {error}"}
        exit_code = 2
    rendered = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(f"{'MATCH' if exit_code == 0 else 'MISMATCH' if exit_code == 1 else 'INVALID EVIDENCE'}: {args.output}")
    else:
        print(rendered, end="")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
