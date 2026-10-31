"""Run the ORIGINAL and the REFACTORED bench/arc_bench.py as real subprocesses with the same
arguments and compare exit code, stdout and stderr (paths and addresses normalised)."""
from __future__ import annotations

import re
import subprocess
import sys

import os

ORIG = os.environ["ARCBENCH_ORIG_REPO"]   # checkout with the original single-file arc_bench.py
NEW = os.environ["ARCBENCH_NEW_REPO"]     # checkout with the split

CASES = [
    ["--help"],
    ["--item", "0", "--base", "/nonexistent_dir"],
    ["--split", "dev", "--item", "99999999"],
    ["--item", "notanint"],
    ["--item", "0", "--vocab-learn"],                          # leak-guard refusal path
    ["--item", "0", "--work-dir", "/tmp/_wd_cmp", "--consume-bundle"],
    ["--item", "0", "--ablate-gate", "not_a_gate"],
    ["--refinement-max-attempts", "99999", "--item", "0"],      # parser.error path
]


def norm(s: str, root: str) -> str:
    s = s.replace(root, "<ROOT>")
    s = re.sub(r"0x[0-9a-f]+", "0xADDR", s)
    s = re.sub(r"line \d+", "line N", s)
    return s


def run(root: str, args: list[str]):
    p = subprocess.run([sys.executable, "bench/arc_bench.py", *args], cwd=root,
                       capture_output=True, text=True, timeout=120)
    return p.returncode, norm(p.stdout, root), norm(p.stderr, root)


bad = 0
for args in CASES:
    a, b = run(ORIG, args), run(NEW, args)
    same = a == b
    tail = (a[2].strip().splitlines() or a[1].strip().splitlines() or [""])[-1][:90]
    print(f"{'SAME ' if same else 'DIFF '} exit={a[0]}/{b[0]}  {' '.join(args)[:58]:<58} | {tail}")
    if not same:
        bad += 1
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                print("    field", ["exit", "stdout", "stderr"][i], "\n      orig:", repr(x)[-300:], "\n      new :", repr(y)[-300:])
print("\nALL CASES IDENTICAL" if not bad else f"\n{bad} CASE(S) DIFFER")
sys.exit(1 if bad else 0)
