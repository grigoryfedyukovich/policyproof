"""
ConditionalQA — Terminal Extractor
===================================
Reads the original ConditionalQA JSON files and prints each QA item in
plain, readable text.  Designed to be extended: the --item flag lets you
target a single ID so you can pipe its output directly into your tool.

Usage
-----
  # print all dev items
  python extract_conditionalqa.py --base ../ConditionalQA/v1_0

  # only items that have conditional answers
  python extract_conditionalqa.py --base ../ConditionalQA/v1_0 --filter conditional

  # only items with multiple answers
  python extract_conditionalqa.py --base ../ConditionalQA/v1_0 --filter multi

  # only not-answerable items
  python extract_conditionalqa.py --base ../ConditionalQA/v1_0 --filter unanswerable

  # a single item by ID
  python extract_conditionalqa.py --base ../ConditionalQA/v1_0 --item dev-2

  # use the train split instead
  python extract_conditionalqa.py --base ../ConditionalQA/v1_0 --split train

  # page through output
  python extract_conditionalqa.py --base ../ConditionalQA/v1_0 | less

  # later: pipe a single item into your tool
  python extract_conditionalqa.py --base ../ConditionalQA/v1_0 --item dev-42 | your_tool verify
"""

import argparse
import json
import os
import re
import sys
import textwrap

# ── configuration ─────────────────────────────────────────────────────────────

DEFAULT_BASE = "./ConditionalQA-master/v1_0"
SEPARATOR    = "─" * 72


# ── helpers ───────────────────────────────────────────────────────────────────

def strip_html(text: str) -> str:
    """Remove HTML tags and collapse whitespace."""
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def wrap(text: str, width: int = 72, indent: str = "  ") -> str:
    return textwrap.fill(
        text, width=width,
        initial_indent=indent,
        subsequent_indent=indent,
    )


def format_item(item: dict, doc_title: str = "") -> str:
    """Return a single QA item as a human-readable string block."""
    lines = []
    W = lines.append

    W(SEPARATOR)
    W(f"ID       : {item['id']}")
    if doc_title:
        W(f"Document : {doc_title}")
    W(f"URL      : {item['url']}")
    W("")

    # scenario
    W("SCENARIO")
    W(wrap(item["scenario"]))
    W("")

    # question
    W("QUESTION")
    W(wrap(item["question"]))
    W("")

    # answers
    if item["not_answerable"]:
        W("ANSWER   : [not answerable from source text]")
    else:
        answers = item["answers"]
        if len(answers) == 1:
            ans_text, conditions = answers[0]
            W(f"ANSWER   : {ans_text}")
            if conditions:
                W("")
                W("CONDITIONS (answer holds only when)")
                for i, cond in enumerate(conditions, 1):
                    W(wrap(strip_html(cond), indent=f"  {i}. "))
        else:
            W(f"ANSWERS  : {len(answers)} branches")
            for i, (ans_text, conditions) in enumerate(answers, 1):
                W("")
                W(f"  Branch {i}: {ans_text}")
                if conditions:
                    for cond in conditions:
                        W(wrap(strip_html(cond), indent="    IF: "))

    # evidences
    if item.get("evidences"):
        W("")
        W("EVIDENCE (source spans)")
        for ev in item["evidences"]:
            W(wrap(strip_html(ev), indent="  • "))

    W("")
    return "\n".join(lines)


# ── loading ───────────────────────────────────────────────────────────────────

def load_split(base: str, split: str) -> list:
    path = os.path.join(base, f"{split}.json")
    if not os.path.exists(path):
        sys.exit(f"ERROR: file not found: {path}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_docs(base: str) -> dict:
    """Return {url: title} from documents.json."""
    path = os.path.join(base, "documents.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        docs = json.load(f)
    return {d["url"]: d.get("title", "") for d in docs}


# ── filtering ─────────────────────────────────────────────────────────────────

FILTERS = {
    "all":          lambda i: True,
    "conditional":  lambda i: any(len(a[1]) > 0 for a in i["answers"]),
    "multi":        lambda i: len(i["answers"]) > 1,
    "unanswerable": lambda i: i["not_answerable"],
    "answerable":   lambda i: not i["not_answerable"],
}


# ── main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Print ConditionalQA items as human-readable text.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--base",
        default=DEFAULT_BASE,
        help="Path to the v1_0 directory (default: %(default)s)",
    )
    parser.add_argument(
        "--split",
        choices=["dev", "train"],
        default="dev",
        help="Which split to read (default: dev)",
    )
    parser.add_argument(
        "--filter",
        choices=list(FILTERS.keys()),
        default="all",
        help=(
            "Subset to print: "
            "all | conditional (has conditions) | "
            "multi (multiple answers) | "
            "unanswerable | answerable  (default: all)"
        ),
    )
    parser.add_argument(
        "--item",
        metavar="ID",
        default=None,
        help="Print a single item by its ID (e.g. dev-2). Ignores --filter.",
    )
    parser.add_argument(
        "--no-docs",
        action="store_true",
        help="Skip loading documents.json (slightly faster).",
    )
    args = parser.parse_args()

    # load
    items      = load_split(args.base, args.split)
    doc_titles = {} if args.no_docs else load_docs(args.base)

    # single-item mode
    if args.item:
        matches = [i for i in items if i["id"] == args.item]
        if not matches:
            sys.exit(f"ERROR: no item with id '{args.item}' in {args.split} split")
        print(format_item(matches[0], doc_titles.get(matches[0]["url"], "")))
        return

    # filtered mode
    predicate = FILTERS[args.filter]
    selected  = [i for i in items if predicate(i)]

    if not selected:
        sys.exit(f"No items match filter '{args.filter}' in {args.split} split.")

    # summary header
    print(SEPARATOR)
    print(f"ConditionalQA  |  split: {args.split}  |  "
          f"filter: {args.filter}  |  {len(selected)} items")
    print(SEPARATOR)
    print()

    for item in selected:
        print(format_item(item, doc_titles.get(item["url"], "")))


if __name__ == "__main__":
    main()
