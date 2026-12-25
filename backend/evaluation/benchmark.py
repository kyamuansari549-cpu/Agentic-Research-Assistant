"""Fair, offline-first research benchmark harness.

Default execution is deterministic and mocked: it validates the benchmark
plumbing and deterministic quality checks without consuming provider credits.
Live comparisons require --live, ARA_BENCHMARK_LIVE=1 and --cases pointing
to a JSON array of public cases. Each case contains question, evidence
(list of id/title/url/passage objects), draft and expected_verdict.
Each provider gets the same writing task and the same independent critique
and repair inputs. Raw drafts require human review for factual accuracy.
"""

from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
import math
import os
import statistics
import time
from collections.abc import Iterable, Sequence
from pathlib import Path

from app.tools.evidence import check_draft, collect, content_terms, select_evidence

TOPICS_PATH = Path(__file__).with_name("topics.json")
MOCK_PROVIDERS = ("mock-groq", "mock-gemini", "mock-nvidia")


def load_topics(path: str | Path = TOPICS_PATH) -> list[dict]:
    topics = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(topics, list) or not topics:
        raise ValueError("topics file must contain a non-empty JSON list")
    for topic in topics:
        for field in ("id", "category", "question", "expected_angles", "rubric"):
            if field not in topic:
                raise ValueError(f"topic is missing {field}: {topic!r}")
    return topics


def percentile(values: Sequence[float], pct: float) -> float | None:
    """Nearest-rank percentile; returns None for an empty sample."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def median(values: Sequence[float]) -> float | None:
    return statistics.median(values) if values else None


def retrieval_metrics(retrieved_ids: Sequence[str], relevant_ids: Iterable[str]) -> dict:
    """Precision/recall/F1/MRR for one ranked retrieval result."""
    relevant = set(relevant_ids)
    retrieved = list(dict.fromkeys(retrieved_ids))
    hits = [item for item in retrieved if item in relevant]
    precision = len(hits) / len(retrieved) if retrieved else 0.0
    recall = len(hits) / len(relevant) if relevant else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    reciprocal_rank = 0.0
    for index, item in enumerate(retrieved, 1):
        if item in relevant:
            reciprocal_rank = 1 / index
            break
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "mrr": round(reciprocal_rank, 4),
        "retrieved": len(retrieved),
        "relevant_retrieved": len(hits),
        "relevant_total": len(relevant),
    }


def _evidence_records(topic: dict) -> list[dict]:
    angles = topic["expected_angles"]
    return [
        {
            "title": f"{topic['question']} evidence one",
            "href": f"https://example.org/{topic['id']}/one",
            "body": (
                f"Evidence about {topic['question']} covers {angles[0]} and "
                f"{angles[1]}. The measured value was 22 percent in the fixture."
            ),
            "provider": "fixture",
        },
        {
            "title": f"{topic['question']} evidence two",
            "href": f"https://example.net/{topic['id']}/two",
            "body": (
                f"Further evidence about {topic['question']} covers {angles[2]} "
                f"and {angles[3]}. Limitations and uncertainty remain."
            ),
            "provider": "fixture",
        },
    ]


def evidence_fixture(topic: dict) -> list[dict]:
    return collect(_evidence_records(topic))


def evidence_hash(evidence: Sequence[dict]) -> str:
    payload = json.dumps(evidence, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(payload).hexdigest()


def _angle_coverage(topic: dict, text: str) -> float:
    terms = content_terms(text)
    covered = 0
    for angle in topic["expected_angles"]:
        angle_terms = content_terms(angle)
        if angle_terms and len(angle_terms & terms) / len(angle_terms) >= 0.5:
            covered += 1
    return round(covered / len(topic["expected_angles"]), 4)


class MockProvider:
    """Deterministic provider used only to exercise the benchmark harness."""

    def __init__(self, name: str):
        self.name = name

    def write(self, topic: dict, evidence: Sequence[dict]) -> str:
        angles = topic["expected_angles"]
        return (
            f"The evidence covers {angles[0]} and {angles[1]}. [S1]\n"
            f"The measured value was 22 percent in the fixture. [S1]\n"
            f"The evidence also covers {angles[2]} and {angles[3]}, "
            f"with limitations and uncertainty. [S2]"
        )

    def critique(self, draft: str, evidence: Sequence[dict]) -> str:
        _, issues, _ = check_draft(draft, list(evidence))
        return "REVISE" if issues else "APPROVE"

    def revise(self, topic: dict, flawed: str, evidence: Sequence[dict]) -> str:
        return self.write(topic, evidence)


def _base_row(topic: dict, provider: str, category: str, digest: str, started: float) -> dict:
    return {
        "topic_id": topic["id"],
        "category": topic["category"],
        "benchmark": category,
        "provider": provider,
        "mode": "mock",
        "evidence_hash": digest,
        "latency_seconds": round(time.monotonic() - started, 6),
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
        "estimated_cost_usd": None,
        "cost_status": "unavailable",
        "retries": 0,
        "failed_calls": 0,
    }


def run_benchmark(topics: Sequence[dict], providers: Sequence[str] = MOCK_PROVIDERS) -> dict:
    rows: list[dict] = []
    for topic in topics:
        evidence = evidence_fixture(topic)
        digest = evidence_hash(evidence)

        # Retrieval is provider-independent and scored against labelled fixtures.
        candidates = _evidence_records(topic) + [
            {
                "title": "Which dictionary grammar",
                "href": "https://dictionary.example/which",
                "body": "Which is a word used in English grammar sentences.",
                "provider": "fixture",
            },
            {
                "title": "Unrelated cooking page",
                "href": "https://example.com/cooking",
                "body": "A recipe uses flour, water, and an oven.",
                "provider": "fixture",
            },
        ]
        started = time.monotonic()
        selected, metrics = select_evidence(
            candidates, topic["question"], topic["expected_angles"], limit=6
        )
        row = _base_row(topic, "deterministic-retrieval", "retrieval", digest, started)
        row.update(
            retrieval_metrics(
                [source["url"] for source in selected],
                [record["href"] for record in _evidence_records(topic)],
            )
        )
        row["rejected_irrelevant"] = metrics.get("rejected_irrelevant", 0)
        row["duplicates_removed"] = metrics.get("duplicates_removed", 0)
        rows.append(row)

        flawed = "The measured value was 99 percent in the fixture. [S1]"
        for provider_name in providers:
            provider = MockProvider(provider_name)

            # Identical deep-copied evidence for every provider/task.
            started = time.monotonic()
            draft = provider.write(topic, copy.deepcopy(evidence))
            _, issues, cited = check_draft(draft, evidence)
            row = _base_row(topic, provider_name, "writer", digest, started)
            row.update(
                {
                    "citation_valid": not issues,
                    "citation_issues": issues,
                    "cited_sources": cited,
                    "angle_coverage": _angle_coverage(topic, draft),
                    "unsupported_claim_rate": round(len(issues) / 3, 4) if issues else 0.0,
                    "output_tokens": max(1, round(len(draft) / 4)),
                    "token_status": "estimated_mock",
                }
            )
            rows.append(row)

            for label, candidate, expected in (
                ("valid", draft, "APPROVE"),
                ("invalid", flawed, "REVISE"),
            ):
                started = time.monotonic()
                verdict = provider.critique(candidate, copy.deepcopy(evidence))
                row = _base_row(topic, provider_name, "critic", digest, started)
                row.update(
                    {
                        "case": label,
                        "expected_verdict": expected,
                        "verdict": verdict,
                        "correct": verdict == expected,
                        "false_positive": expected == "APPROVE" and verdict != "APPROVE",
                        "false_negative": expected == "REVISE" and verdict == "APPROVE",
                    }
                )
                rows.append(row)

            started = time.monotonic()
            revised = provider.revise(topic, flawed, copy.deepcopy(evidence))
            _, revision_issues, _ = check_draft(revised, evidence)
            row = _base_row(topic, provider_name, "revision", digest, started)
            row.update(
                {
                    "revision_success": not revision_issues,
                    "citation_issues": revision_issues,
                    "angle_coverage": _angle_coverage(topic, revised),
                }
            )
            rows.append(row)

    return {
        "mode": "mock",
        "live_calls_made": False,
        "limitations": [
            "Mock providers validate harness plumbing only; they do not measure real model quality.",
            "Token counts for mock writing are character-based estimates.",
            "Cost is unavailable (null) because no live provider pricing was used.",
            "Retrieval fixtures are curated and small; they are not a web-scale relevance benchmark.",
        ],
        "topics": len(topics),
        "providers": list(providers),
        "rows": rows,
        "aggregate": aggregate(rows),
    }


def aggregate(rows: Sequence[dict]) -> list[dict]:
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        groups.setdefault((row["benchmark"], row["provider"]), []).append(row)
    summary = []
    for (benchmark, provider), items in sorted(groups.items()):
        latencies = [item["latency_seconds"] for item in items]
        entry = {
            "benchmark": benchmark,
            "provider": provider,
            "n": len(items),
            "median_latency_seconds": median(latencies),
            "p95_latency_seconds": percentile(latencies, 95),
            "estimated_cost_usd": None,
            "cost_status": "unavailable",
        }
        for metric in (
            "precision", "recall", "f1", "mrr", "angle_coverage",
            "unsupported_claim_rate",
        ):
            values = [item[metric] for item in items if isinstance(item.get(metric), (int, float))]
            entry[f"mean_{metric}"] = round(statistics.mean(values), 4) if values else None
        for metric in ("citation_valid", "correct", "revision_success"):
            values = [item[metric] for item in items if isinstance(item.get(metric), bool)]
            entry[f"{metric}_rate"] = (
                round(sum(values) / len(values), 4) if values else None
            )
        summary.append(entry)
    return summary


def write_results(results: dict, out_dir: str | Path) -> dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {
        "json": out / "benchmark.json",
        "csv": out / "benchmark.csv",
        "markdown": out / "benchmark.md",
    }
    paths["json"].write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    rows = results["rows"]
    fieldnames = sorted({key for row in rows for key in row})
    with paths["csv"].open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: json.dumps(value, ensure_ascii=False)
                    if isinstance(value, (list, dict))
                    else value
                    for key, value in row.items()
                }
            )

    lines = [
        "# Research benchmark report",
        "",
        f"- Mode: **{results['mode']}**",
        f"- Live calls made: **{str(results['live_calls_made']).lower()}**",
        f"- Topics: **{results['topics']}**",
        "- Cost: **unavailable** (null in JSON; no live pricing used)",
        "",
        "## Aggregate",
        "",
        "| Benchmark | Provider | n | Median latency (s) | P95 latency (s) | Key rate |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for item in results["aggregate"]:
        key_rate = (
            item.get("citation_valid_rate")
            if item["benchmark"] == "writer"
            else item.get("correct_rate")
            if item["benchmark"] == "critic"
            else item.get("revision_success_rate")
            if item["benchmark"] == "revision"
            else item.get("mean_f1")
        )
        lines.append(
            f"| {item['benchmark']} | {item['provider']} | {item['n']} | "
            f"{item['median_latency_seconds']} | {item['p95_latency_seconds']} | "
            f"{key_rate if key_rate is not None else 'unavailable'} |"
        )
    lines += ["", "## Limitations", ""]
    lines += [f"- {item}" for item in results["limitations"]]
    lines.append("")
    paths["markdown"].write_text("\n".join(lines), encoding="utf-8")
    return paths


def run_live(cases, providers, *, paired=False):
    from app.agents.critic import SYSTEM_PROMPT, _parse_critic
    from app.agents.writer import SYSTEM_PROMPT as writer_prompt
    from app.tools import llm
    from app.usage import Usage, current

    if os.getenv("ARA_BENCHMARK_LIVE") != "1":
        raise ValueError("Live benchmark disabled")
    cfg = llm.settings
    models = {
        "groq": cfg.groq_model if llm._groq_client else None,
        "gemini": cfg.gemini_model if cfg.google_api_key else None,
        "cloudflare": cfg.cloudflare_model if llm._cloudflare_ready() else None,
        "nvidia": llm.nvidia.MODEL if cfg.nvidia_research else None,
    }
    if not providers or any(not models.get(name) for name in providers):
        raise ValueError("Unknown or unconfigured provider. NVIDIA requires local prototype mode.")
    for case in cases:
        if (not case.get("question") or not case.get("draft") or not case.get("evidence")
                or case.get("expected_verdict") not in {"APPROVE", "REVISE", "SEARCH", "INSUFFICIENT_EVIDENCE"}
                or any(not all(item.get(k) for k in ("id", "title", "url", "passage"))
                       for item in case["evidence"])):
            raise ValueError("Invalid benchmark case")
    rows = []
    for case in cases:
        evidence = case["evidence"]
        prompt = json.dumps({"question": case["question"], "evidence": evidence})
        draft_prompt = prompt + "\nDraft\n" + case["draft"]
        tasks = [("writer", writer_prompt, prompt, name, None) for name in providers]
        if not paired:
            tasks.extend((task, system, draft_prompt, name, None)
                         for task, system in (("critic", SYSTEM_PROMPT),
                             ("repair", "Correct the draft using only evidence. Cite each claim with [S#]."))
                         for name in providers)
        for task, system, body, name, author in tasks:
            usage = Usage()
            token = current.set(usage)
            row = dict(provider=name, model=models[name], task=task, question=case["question"],
                       evidence_hash=evidence_hash(evidence))
            try:
                if name == "nvidia":
                    answer = llm._prototype_research(system, body, 0, task)
                else:
                    call = {"groq": llm._call_groq_once, "gemini": llm._call_gemini_once,
                            "cloudflare": llm._call_cloudflare_once}[name]
                    answer = call(system, body, 0, max_tokens=4096 if task == "writer" else 2048)
                row["answer"] = answer
                if paired and task == "writer":
                    tasks.extend(("critic", SYSTEM_PROMPT, prompt + "\nDraft\n" + answer, reviewer, name)
                                 for reviewer in providers)
                if task == "critic":
                    parsed = _parse_critic(answer)
                    row["verdict"] = parsed and parsed["verdict"]
                    if row["verdict"] == "APPROVE" and (parsed["issues"] or parsed["missing"]):
                        row["verdict"] = "INVALID"
                    if not paired:
                        row["correct"] = row["verdict"] == case["expected_verdict"]
                else:
                    row["citation_issues"] = check_draft(answer, evidence)[1]
            except Exception as exc:
                row["error"] = type(exc).__name__
            finally:
                current.reset(token)
            if paired:
                row["writer"] = author or name
            row["seconds"] = usage.summary()["seconds"]
            row["estimated_usd"] = usage.summary()["estimated_usd"] if "answer" in row else None
            row["tokens"] = usage.summary()["tokens"] if "answer" in row else None
            rows.append(row)
    return rows


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mock", action="store_true", help="Run deterministic mock benchmark (default).")
    parser.add_argument("--live", action="store_true", help="Request live providers (double opt-in required).")
    parser.add_argument("--out-dir", default="evaluation/results")
    parser.add_argument("--topics", default=str(TOPICS_PATH))
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--paired", action="store_true", help="Live only. Each provider reviews every generated draft with identical evidence.")
    parser.add_argument("--cases", help="Public fixed-evidence JSON for live runs")
    parser.add_argument("--providers", default="groq,nvidia", help="Comma-separated providers: groq,nvidia,gemini,cloudflare")
    args = parser.parse_args(argv)

    if args.paired and not args.live:
        parser.error("--paired requires --live")
    if args.live:
        if os.environ.get("ARA_BENCHMARK_LIVE") != "1":
            parser.error("--live also requires ARA_BENCHMARK_LIVE=1; no live calls were made")
        if args.mock or not args.cases or (args.limit is not None and args.limit < 1):
            parser.error("Use --live with --cases and a positive limit")
        cases = json.loads(Path(args.cases).read_text(encoding="utf8"))
        rows = run_live(cases[:args.limit], args.providers.split(","), paired=args.paired)
        directory = Path(args.out_dir)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "live.json").write_text(json.dumps(rows, indent=2), encoding="utf8")
        return int(any("error" in row for row in rows))

    topics = load_topics(args.topics)
    if args.limit is not None:
        topics = topics[: max(0, args.limit)]
    results = run_benchmark(topics)
    paths = write_results(results, args.out_dir)
    print(
        f"Mock benchmark complete: {len(topics)} topics, {len(results['rows'])} rows. "
        f"Wrote {paths['json']}, {paths['csv']}, {paths['markdown']}. No live calls were made."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
