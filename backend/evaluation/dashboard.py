"""Aggregate benchmark output without publishing questions, prompts or model answers."""

import argparse
import json
import math
from collections import defaultdict
from html import escape
from pathlib import Path


def rate(values):
    measured = [v for v in values if isinstance(v, bool)]
    return f"{sum(measured)}/{len(measured)}" if measured else "—"


def dashboard(data):
    live = isinstance(data, list)
    records = data if live else data["rows"]
    groups = defaultdict(list)
    for row in records:
        key = (row["provider"], row.get("model", ""), row.get("task") or row.get("benchmark"))
        groups[key].append(row)
    title = "Live provider calls" if live else "Mock benchmark · no live requests"
    body = []
    for (provider, model, task), rows in sorted(groups.items()):
        times = sorted(r.get("seconds", r.get("latency_seconds")) for r in rows)
        costs = [r.get("estimated_usd") for r in rows]
        valid = [
            not r["citation_issues"] if "citation_issues" in r else r.get("citation_valid")
            for r in rows
        ]
        cells = [
            provider,
            model or "—",
            task,
            len(rows),
            sum("error" in r for r in rows),
            f"{times[math.ceil(len(times) * 0.95) - 1]:.5f}",
            rate(valid),
            rate(r.get("correct") for r in rows),
            f"${sum(costs):.5f}" if None not in costs else "—",
        ]
        body.append("<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in cells) + "</tr>")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Research evaluation</title><style>
body{{font:16px/1.6 system-ui;color:#163734;background:#f4f7f6;max-width:1100px;margin:5vh auto;padding:1rem}}
small{{color:#146551;font-weight:bold}}section{{overflow:auto}}table{{width:100%;border-collapse:collapse;background:white}}
td,th{{padding:12px;text-align:left;border-bottom:1px solid #dae5e1}}th{{background:#123f3c;color:white}}
tbody tr:hover{{background:#e5f1ec}}p{{max-width:80ch}}</style>
<small>RESEARCH ASSISTANT / EVALUATION</small><h1>{title}</h1>
<p>{len(records)} task results across {len(groups)} groups. Timings measure individual tasks.
Mock timings exclude model inference and networking. Automated citation checks cannot measure factual accuracy.</p>
<section><table><thead><tr><th>Provider</th><th>Model</th><th>Task</th><th>Runs</th><th>Errors</th>
<th>P95 (s)</th><th>Citation checks passed</th><th>Expected decision matched</th><th>Estimated total</th>
</tr></thead><tbody>{"".join(body)}</tbody></table></section>
<p>Fractions use only scored cases. A dash means unavailable. Costs require prices and reported token counts for every row in the group.</p></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    args.results.with_suffix(".html").write_text(
        dashboard(json.loads(args.results.read_text(encoding="utf8"))), encoding="utf8"
    )
