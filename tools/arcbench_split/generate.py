"""Generate bench/arcbench/*.py from the pristine bench/arc_bench.py.

Everything is derived from the original AST; function bodies are moved verbatim
except for the small, explicit set of mechanical rewrites listed in REWRITES.md
(generated alongside).  verify.py proves the claim.
"""
from __future__ import annotations

import ast
import shutil
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from analysis import Unit, analyze, read_source  # noqa: E402
from scopes import Ref  # noqa: E402

import os  # noqa: E402

# Where bench/ lives in the checkout to write into.
OUT_ROOT = Path(os.environ.get("ARCBENCH_BENCH_DIR", Path(__file__).resolve().parents[2] / "bench")).resolve()
PKG = OUT_ROOT / "arcbench"

STATE_NAMES_MODULE = "state"
CLI_ARGS_MODULE = "cli_args"

# stdlib / third-party names the original imported at top level -> canonical import line
PLAIN_IMPORTS = ["argparse", "difflib", "hashlib", "json", "os", "re", "shlex", "shutil",
                 "subprocess", "sys", "tempfile", "textwrap", "time", "uuid"]
FROM_IMPORTS = {
    "Counter": ("collections", "Counter"),
    "UTC": ("datetime", "UTC"),
    "datetime": ("datetime", "datetime"),
    "Path": ("pathlib", "Path"),
    "TYPE_CHECKING": ("typing", "TYPE_CHECKING"),
    "Any": ("typing", "Any"),
    "cast": ("typing", "cast"),
}
# Imported at module top in the original, *after* the sys.path bootstrap; they now live in
# bootstrap.py (which does that bootstrap) and are referenced as bootstrap.<name>.
BOOTSTRAP_EXPORTS = {"RefinementRuntime": "bootstrap", "RefinementStopped": "bootstrap"}

MODULE_DOCS = {
    "bootstrap": "Process bootstrap: line-buffered stdio, repo paths and ``sys.path`` setup.\n\nImported first by every other module, so ``app.*`` and the sibling bench scripts\n(``refinement_runtime``, ``nl2logic_preprocessor`` ...) are importable.  Also owns the\ntwo imports that depend on that setup: ``RefinementRuntime`` and ``RefinementStopped``.",
    "state": "Mutable per-run state shared across the arcbench modules.\n\nAlways read as ``state.NAME`` and write as ``state.NAME = ...``.  A\n``from .state import NAME`` would capture a stale copy as soon as ``main()``\nreassigns it.",
    "constants": "Shared CLI/default constants.",
    "leakguard": "Benchmark-leak firewall: forbidden-key scan, held-out strings, evidence-source resolution.",
    "llm_config": "LLM provider configuration: .env loading, CLI overrides, model recommendations.",
    "prompts": "Prompt cards for the DSL and the policy-unit / premise / question prompts.",
    "console": "Terminal output helpers (headers, ok/warn/err lines, wrapped fields).",
    "dataset": "ConditionalQA loading and HTML-to-text helpers.",
    "bench_errors": "Exceptions raised by the benchmark runner.",
    "workfiles": "Work-directory I/O: replay responses and emitted prompt packs.",
    "frontier_bundle": "Progressive-frontier bundles: manifests, isolated phase packs, emit/advance.",
    "llm_calls": "Raw LLM call machinery: token accounting, JSON salvage, retries, ``_raw_call``.",
    "phase2_coerce": "Phase 2 expression/envelope normalisation.",
    "phase2_atoms": "Phase 2 CAR-atom path for scenario and question translation.",
    "atom_coercion": "Deterministic coercion of model-supplied atom lists.",
    "raw_normalize": "Normalisation of raw model envelopes and symbol collection.",
    "question_match": "Structural (no-LLM) outcome-symbol inference and question relevance.",
    "trust_reviews": "Policy-materiality, proof-trust and target-fidelity reviews.",
    "unmatched_question": "Handling of questions that match no policy outcome.",
    "sat_diagnostics": "SAT-suspect routing and antecedent-blocker diagnostics.",
    "frontier_diagnostics": "Progressive-frontier diagnostics and scenario-grounding review.",
    "action_identity": "Action neighbour / identity diagnostics.",
    "outcomes": "Outcome inference and necessity-guard discharge.",
    "refine_bundle": "Refine bundles: target identification and bundle writing.",
    "core_check": "Core-check bundle construction and consumption.",
    "phase_fills": "Phase fill compatibility checks and refine addenda.",
    "action_identity_review": "Action-identity review prompts, validation, previews and archives.",
    "refine_apply": "Applying refinement fills and maintaining refinement history.",
    "formalize": "Heuristic sufficiency rules, ``_raw_formalize*`` and composition validation.",
    "vocab_ontology": "Policy vocabulary ontology loading and symbol normalisation.",
    "formalize_preprocess": "Preprocessor-driven formalisation: atom-response parsing, repair.",
    "answer_gates": "Conclusion/sink helpers, force-abstain computation and gate controls.",
    "fragmentation": "Fragmented-conjunction sensitivity gate.",
    "deontic_axioms": "Deontic exclusion axioms and tautology checks.",
    "translate": "Scenario/question translation (``_raw_translate_*``, ``_raw_encode_*``).",
    "scoring": "Environment checks, wh-value hints and answer scoring.",
    "deferred": "Deferred-emit exit path and refinement-candidate validation.",
    "cli_args": "Command-line argument parser for ``arc_bench``.",
    "cli": "``main()``: the end-to-end ConditionalQA runner.",
    "strict": "Strict (sealed-protocol) runner: ``strict_main`` and helpers.",
}


@dataclass
class Chunk:
    module: str
    names: list[str]
    kind: str
    lines: list[str]                     # final text lines (edits applied)
    start: int                           # original start line (ordering)
    end: int
    slice_start: int
    refs: list[Ref] = field(default_factory=list)   # refs whose spans survive in the final text
    aliases: set[str] = field(default_factory=set)  # sibling modules referenced
    gap_before: bool = True


def is_file_parent(n: ast.AST) -> bool:
    """Matches ``Path(__file__).resolve().parent``."""
    if not (isinstance(n, ast.Attribute) and n.attr == "parent"):
        return False
    c = n.value
    if not (isinstance(c, ast.Call) and not c.args and isinstance(c.func, ast.Attribute)
            and c.func.attr == "resolve"):
        return False
    p = c.func.value
    return (isinstance(p, ast.Call) and isinstance(p.func, ast.Name) and p.func.id == "Path"
            and len(p.args) == 1 and isinstance(p.args[0], ast.Name) and p.args[0].id == "__file__")


def inside(a: ast.AST, b: ast.AST) -> bool:
    """span(a) within span(b) (single-line nodes only for our purposes)."""
    return (a.lineno, a.col_offset) >= (b.lineno, b.col_offset) and \
           (a.end_lineno, a.end_col_offset) <= (b.end_lineno, b.end_col_offset)


def apply_line_edits(line: str, edits: list[tuple[int, int, str]]) -> str:
    b = line.encode("utf-8")
    for s, e, rep in sorted(edits, key=lambda x: -x[0]):
        b = b[:s] + rep.encode("utf-8") + b[e:]
    return b.decode("utf-8")


def build_chunks():
    src, lines, tree, units, imported, owner = analyze()
    owner = {**owner, **BOOTSTRAP_EXPORTS}
    state_names = {n for n, m in owner.items() if m == STATE_NAMES_MODULE}
    skip = {"_REPO_ROOT", "_BACKEND", "_BENCH_DIR"}           # hand-written in bootstrap.py
    chunks: list[Chunk] = []
    replaced_spans: list[ast.AST] = []

    for u in units:
        if set(u.names) <= skip:
            continue
        edits: dict[int, list[tuple[int, int, str]]] = defaultdict(list)
        del_lines: set[int] = set()
        repl_lines: dict[int, str] = {}
        file_nodes = [n for n in ast.walk(u.node) if is_file_parent(n)]

        for r in u.refs:
            n = r.node
            if any(inside(n, f) for f in file_nodes):
                continue
            if r.name in owner and owner[r.name] != u.module:
                if r.ctx != "load" and r.name not in state_names:
                    raise SystemExit(f"cross-module STORE of non-state name {r.name} in {u.names}")
                edits[n.lineno].append((n.col_offset, n.end_col_offset, f"{owner[r.name]}.{r.name}"))
        for f in file_nodes:
            assert f.lineno == f.end_lineno
            edits[f.lineno].append((f.col_offset, f.end_col_offset, "bootstrap._BENCH_DIR"))

        for g in ast.walk(u.node):
            if isinstance(g, ast.Global):
                keep = [x for x in g.names if x not in state_names or u.module == STATE_NAMES_MODULE]
                if len(keep) == len(g.names):
                    continue
                assert g.lineno == g.end_lineno
                indent = " " * g.col_offset
                if keep:
                    repl_lines[g.lineno] = f"{indent}global {', '.join(keep)}"
                else:
                    del_lines.add(g.lineno)

        # surviving refs (for import need analysis)
        surviving = [r for r in u.refs if not any(inside(r.node, f) for f in file_nodes)]
        aliases = {owner[r.name] for r in surviving if r.name in owner and owner[r.name] != u.module}
        if file_nodes:
            aliases.add("bootstrap")

        text = {}
        for ln in range(u.slice_start, u.end + 1):
            if ln in del_lines:
                continue
            line = repl_lines.get(ln, lines[ln - 1])
            if ln in edits:
                line = apply_line_edits(line, edits[ln])
            text[ln] = line

        if u.names == ["main"]:
            chunks.extend(split_main(u, text, lines, surviving, aliases, owner))
            continue
        chunks.append(Chunk(u.module, u.names, u.kind, [text[k] for k in sorted(text)],
                            u.start, u.end, u.slice_start, surviving, aliases))
    return src, lines, tree, units, imported, owner, chunks


def split_main(u: Unit, text: dict[int, str], lines: list[str], refs: list[Ref],
               aliases: set[str], owner: dict[str, str]) -> list[Chunk]:
    """Carve ``build_parser()`` out of ``main()`` (the argparse block is self-contained)."""
    fn = u.node
    body = fn.body
    p_idx = next(i for i, st in enumerate(body)
                 if isinstance(st, ast.Assign) and isinstance(st.targets[0], ast.Name)
                 and st.targets[0].id == "parser" and "ArgumentParser" in ast.get_source_segment(
                     read_source(), st.value))
    a_idx = next(i for i, st in enumerate(body)
                 if isinstance(st, ast.Assign) and isinstance(st.targets[0], ast.Name)
                 and st.targets[0].id == "args" and "parse_args" in ast.get_source_segment(
                     read_source(), st.value))
    L1, L2 = body[p_idx].lineno, body[a_idx - 1].end_lineno
    # the parser block must define only `parser` and nothing later code needs
    stored = {n.id for st in body[p_idx:a_idx] for n in ast.walk(st)
              if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    assert stored == {"parser"}, stored

    def in_block(r: Ref) -> bool:
        return L1 <= r.node.lineno <= L2

    parser_refs = [r for r in refs if in_block(r)]
    main_refs = [r for r in refs if not in_block(r)]
    parser_aliases = {owner[r.name] for r in parser_refs if r.name in owner and owner[r.name] != "cli"}
    main_aliases = {owner[r.name] for r in main_refs if r.name in owner and owner[r.name] != "cli"}
    main_aliases.add(CLI_ARGS_MODULE)

    block = [text[k] for k in range(L1, L2 + 1)]
    bp_lines = [
        "def build_parser() -> argparse.ArgumentParser:",
        '    """Build the arc_bench argument parser (extracted verbatim from ``main()``)."""',
        *block,
        "    return parser",
    ]
    ks = sorted(text)
    pre = [text[k] for k in ks if k < L1]
    post = [text[k] for k in ks if k > L2]
    # `parser = ...` ArgumentParser block replaced by a call
    new_main = pre + ["    parser = cli_args.build_parser()"] + post

    # The original comment about `global` ordering is stale once state lives in state.py.
    joined = "\n".join(new_main)
    stale = ("    # Declare once at the top. A second `global _WORK_DIR` later in this\n"
             "    # function (after any assignment) is a SyntaxError in CPython.\n")
    assert stale in joined + "\n", "main() prologue changed; update split_main"
    joined = (joined + "\n").replace(
        stale,
        "    # Run-state (_WORK_DIR, _LLM_PROVIDER_NAME, ...) lives in state.py and is\n"
        "    # assigned as ``state.NAME = ...`` (see state.py for why).\n", 1).rstrip("\n")
    new_main = joined.split("\n")

    return [
        Chunk(CLI_ARGS_MODULE, ["build_parser"], "def", bp_lines, L1, L2, L1, parser_refs,
              parser_aliases, True),
        Chunk(u.module, u.names, u.kind, new_main, u.start, u.end, u.slice_start, main_refs,
              main_aliases),
    ]


# ---------------------------------------------------------------------------
def header_for(module: str, chunks: list[Chunk], imported: dict, owner: dict) -> str:
    need: set[str] = set()
    for c in chunks:
        for r in c.refs:
            if r.name in owner:
                continue
            need.add(r.name)
    out = ["from __future__ import annotations", ""]
    doc = MODULE_DOCS[module]
    plain = [m for m in PLAIN_IMPORTS if m in need]
    fr = defaultdict(list)
    for nm, (mod, orig) in FROM_IMPORTS.items():
        if nm in need or (nm == "TYPE_CHECKING" and "LLMSettings" in need):
            fr[mod].append(orig)
    lines = [f"import {m}" for m in plain]
    for mod in sorted(fr):
        lines.append(f"from {mod} import {', '.join(sorted(fr[mod], key=lambda s: (0 if s.isupper() else 1 if s[0].isupper() else 2, s)))}")
    sib = sorted({a for c in chunks for a in c.aliases if a != module})
    rel = []
    if sib:
        one = f"from . import {', '.join(sib)}"
        rel = [one] if len(one) <= 88 else ["from . import ("] + [f"    {a}," for a in sib] + [")"]
    boot_dep = []
    tc = ["", "if TYPE_CHECKING:", "    from app.llm.config import LLMSettings"] if "LLMSettings" in need else []
    docstr = f'"""{doc}"""' if "\n" not in doc else f'"""{doc}\n"""'
    parts = [docstr, ""] + out
    if lines:
        parts += lines + [""]
    if rel or boot_dep:
        if boot_dep and "bootstrap" not in sib:
            rel = ["from . import bootstrap  # noqa: F401  (sys.path side effect)"] + rel
        parts += rel + boot_dep + [""]
    if tc:
        parts += tc[1:] + [""]
    return "\n".join(parts).rstrip("\n") + "\n"


def lstrip_blank(lines: list[str]) -> list[str]:
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    return lines[i:]


def main():
    src, lines, tree, units, imported, owner, chunks = build_chunks()
    # CLI_ARGS chunk ownership
    owner = dict(owner)
    owner["build_parser"] = CLI_ARGS_MODULE
    by_mod: dict[str, list[Chunk]] = defaultdict(list)
    for c in chunks:
        by_mod[c.module].append(c)

    if PKG.exists():
        shutil.rmtree(PKG)
    PKG.mkdir(parents=True)

    for module, cs in by_mod.items():
        cs.sort(key=lambda c: c.start)
        body: list[str] = []
        prev: Chunk | None = None
        for c in cs:
            ls = lstrip_blank(c.lines)
            contiguous = prev is not None and c.slice_start == prev.end + 1 and c.module == prev.module
            if prev is None:
                pass
            elif c.kind in ("def", "class") or not contiguous:
                body += ["", ""]
            else:
                # keep the original grouping of adjacent constants
                lead = len(c.lines) - len(ls)
                body += [""] * min(lead, 2)
            body += ls
            prev = c
        first = next((l for l in body if l.strip()), "")
        gap = "\n\n" if first.startswith(("def ", "class ", "@", "async def ")) else "\n"   # isort/ruff I001
        text = header_for(module, cs, imported, owner) + gap + "\n".join(body).rstrip("\n") + "\n"
        (PKG / f"{module}.py").write_text(text, encoding="utf-8")

    write_bootstrap()
    names = write_manifest(by_mod, owner)
    import support
    support.write_all(PKG, OUT_ROOT, read_source(), MODULE_DOCS, names)
    import split_cli
    split_cli.write_split(PKG)
    print(f"generated {len(by_mod) + 1} modules, {len(owner)} top-level names")
    return by_mod, owner


def write_bootstrap():
    (PKG / "bootstrap.py").write_text('''"""{doc}
"""
from __future__ import annotations

import sys
from pathlib import Path

# Line-buffer stdout/stderr when redirected to a file so a hard kill
# (OOM / external wall-clock) mid-Phase-2a still leaves a readable trail
# instead of truncating the last few KB of fully-buffered output.
# Equivalent to running under `python -u` / PYTHONUNBUFFERED=1.
try:
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
    sys.stderr.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
except Exception:
    pass

# ── path bootstrap ────────────────────────────────────────────────────────────
# This file lives in bench/arcbench/, so the repo root is three levels up
# (the original single-file arc_bench.py sat in bench/ and used two).
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
# Allow importing nl2logic_preprocessor from the same directory as the
# arc_bench.py entry point (bench/) or from artifacts/ during local experiments.
_BENCH_DIR = Path(__file__).resolve().parent.parent
if str(_BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(_BENCH_DIR))

# These need the sys.path entries above; other modules use them as bootstrap.<name>.
from refinement_runtime import RefinementRuntime  # noqa: E402, F401
from app.refinement.controller import RefinementStopped  # noqa: E402, F401
'''.replace("{doc}", MODULE_DOCS["bootstrap"]), encoding="utf-8")


def write_manifest(by_mod, owner):
    order_head = ["bootstrap", "state", "constants", "bench_errors", "console"]
    plan_order = [m for m in sorted(by_mod, key=lambda m: min(c.start for c in by_mod[m]))
                  if m not in order_head]
    order = order_head + plan_order
    lines = ['"""Generated by tools/generate.py: module load order and name -> module index."""',
             "from __future__ import annotations", "", "MODULE_ORDER = (",
             *[f'    "{m}",' for m in order], ")", "",
             "# Every top-level name of the former single-file arc_bench.py -> the module that owns it.",
             "OWNERS = {"]
    for n in sorted(owner):
        lines.append(f'    "{n}": "{owner[n]}",')
    lines += ["}", "",
              "# Names the old arc_bench.py imported at top level; kept reachable as arc_bench.<name>.",
              "IMPORTED = {"]
    imps = {m: (m, None) for m in PLAIN_IMPORTS}
    for nm, (mod, orig) in FROM_IMPORTS.items():
        imps[nm] = (mod, orig)
    for k in sorted(imps):
        lines.append(f'    "{k}": {imps[k]!r},')
    lines += ["}", ""]
    (PKG / "_manifest.py").write_text("\n".join(lines), encoding="utf-8")
    return order


if __name__ == "__main__":
    main()
