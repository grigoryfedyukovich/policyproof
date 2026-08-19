"""Generate a self-contained HTML report for one arc_bench run."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any


def _esc(value: Any) -> str:
    return html.escape(str(value) if value is not None else "")


def _pre(text: str) -> str:
    return f"<pre>{_esc(text)}</pre>"


def _render_traces(trace_dir: Path) -> str:
    """Collapsible raw prompts / LLM traces from a run's trace directory.

    Picks up the request/response and preprocessing JSON files arc_bench.py
    writes into ``run_dir`` (``NN-<label>-request.json`` /
    ``NN-<label>-response.json``, and ``preprocess_*.json``) and renders
    each as a ``<details>`` block, sorted by filename so numbered call
    traces stay in call order. Best-effort: unreadable or non-JSON files
    are shown as raw text rather than failing the whole report.
    """
    if not trace_dir.is_dir():
        return ""
    paths = sorted(
        p for p in trace_dir.glob("*.json")
        if p.name != "report.html" and p.is_file()
    )
    if not paths:
        return ""
    items = []
    for p in paths:
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
            body = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
        except Exception:
            try:
                body = p.read_text(encoding="utf-8")
            except Exception as exc:
                body = f"(unreadable: {exc})"
        items.append(
            f"<details><summary><code>{_esc(p.name)}</code></summary>{_pre(body)}</details>"
        )
    return f"<h2>Raw prompts &amp; traces</h2>{''.join(items)}"


def generate_html_report(
    *,
    run_id: str,
    item_id: str,
    source_evidence: str,
    policy_module: Any,
    scenario_text: str,
    premise_expr: Any | None,
    conclusion_expr: Any | None,
    finding: Any,
    gold_answer: str,
    verdict_str: str,
    trace_dir: Path | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    """Write ``report.html`` next to traces (or under cwd) and return its path."""
    from app.dsl.renderer import render_expr, render_rule

    out_dir = Path(trace_dir) if trace_dir is not None else Path(".")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "report.html"

    rules_html = []
    try:
        for rule in getattr(policy_module, "rules", ()) or ():
            try:
                body = render_rule(rule)
            except Exception:
                body = str(rule)
            rules_html.append(
                f"<li><strong>{_esc(getattr(rule, 'rule_id', ''))}</strong> "
                f"{_esc(getattr(rule, 'name', ''))}<br/>{_pre(body)}</li>"
            )
    except Exception as exc:
        rules_html.append(f"<li>render error: {_esc(exc)}</li>")

    premise_s = ""
    conclusion_s = ""
    try:
        if premise_expr is not None:
            premise_s = render_expr(premise_expr)
    except Exception:
        premise_s = str(premise_expr)
    try:
        if conclusion_expr is not None:
            conclusion_s = render_expr(conclusion_expr)
    except Exception:
        conclusion_s = str(conclusion_expr)

    finding_s = getattr(finding, "value", finding)
    extra_block = ""
    if extra:
        extra_block = f"<h2>Extra</h2>{_pre(json.dumps(extra, indent=2, default=str))}"

    trace_note = ""
    traces_block = ""
    if trace_dir is not None:
        trace_note = f"<p>Trace directory: <code>{_esc(trace_dir)}</code></p>"
        traces_block = _render_traces(Path(trace_dir))

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>PolicyProof report — {_esc(item_id)}</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 2rem; max-width: 960px; }}
  h1,h2 {{ border-bottom: 1px solid #ddd; padding-bottom: .3rem; }}
  pre {{ background: #f6f8fa; padding: 1rem; overflow: auto; white-space: pre-wrap; }}
  .meta td {{ padding: .25rem .75rem .25rem 0; vertical-align: top; }}
  .pass {{ color: #1a7f37; font-weight: 600; }}
  .fail {{ color: #cf222e; font-weight: 600; }}
  .defer {{ color: #9a6700; font-weight: 600; }}
  details {{ margin: .5rem 0; border: 1px solid #ddd; border-radius: 4px; padding: .4rem .6rem; }}
  details summary {{ cursor: pointer; font-weight: 600; }}
  details pre {{ margin-top: .5rem; }}
</style>
</head>
<body>
<h1>PolicyProof bench report</h1>
<table class="meta">
<tr><td>Run ID</td><td><code>{_esc(run_id)}</code></td></tr>
<tr><td>Item</td><td><code>{_esc(item_id)}</code></td></tr>
<tr><td>Finding</td><td><code>{_esc(finding_s)}</code></td></tr>
<tr><td>Verdict</td><td><span class="{'pass' if 'PASS' in str(verdict_str) else 'fail' if 'FAIL' in str(verdict_str) else 'defer'}">{_esc(verdict_str)}</span></td></tr>
<tr><td>Gold</td><td>{_esc(gold_answer) or '—'}</td></tr>
</table>
{trace_note}
<h2>Source evidence</h2>
{_pre(source_evidence or '')}
<h2>Composed policy rules</h2>
<ul>
{''.join(rules_html) or '<li>(none)</li>'}
</ul>
<h2>Scenario</h2>
{_pre(scenario_text or '')}
<h2>Premise</h2>
{_pre(premise_s)}
<h2>Conclusion</h2>
{_pre(conclusion_s)}
{extra_block}
{traces_block}
</body>
</html>
"""
    out_path.write_text(doc, encoding="utf-8")
    return out_path
