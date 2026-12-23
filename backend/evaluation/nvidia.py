"""Local NVIDIA prototype benchmark using a fixed example."""

import argparse
import getpass
import os
import time

import httpx

from app.tools.evidence import check_draft, collect, source_block
from app.tools.nvidia import MODEL, complete


def benchmark(client, key, model):
    sources = collect(
        [
            {"href": "https://example.org/route-a", "body": "The amber route covers 7 km."},
            {"href": "https://example.org/route-b", "body": "The blue route covers 12 km."},
        ]
    )
    prompt = source_block(sources) + (
        "\nWhich route is shorter? Give both distances on one line, "
        "citing both sources with [S1] and [S2]. No URLs."
    )
    start = time.monotonic()
    draft, _ = complete(client, key, model, [{"role": "user", "content": prompt}])
    elapsed = round(time.monotonic() - start, 2)
    _, issues, cited = check_draft(draft, sources)
    return {
        "model": model,
        "seconds": elapsed,
        "citation_checks_passed": not issues and cited == ["S1", "S2"],
    }


def research(query, key):
    # This CLI runs a single report in its own process without OAuth or database writes.
    os.environ["NVIDIA_API_KEY"] = key
    os.environ["NVIDIA_RESEARCH"] = "true"
    try:
        from app import usage
        from app.graph import research_graph
    finally:
        os.environ.pop("NVIDIA_API_KEY", None)
        os.environ.pop("NVIDIA_RESEARCH", None)

    tracker = usage.Usage()
    token = usage.current.set(tracker)
    try:
        report = research_graph.invoke(
            {
                "job_id": "local-nvidia",
                "query": query,
                "options": {"mode": "deep", "scope": "all", "format": "report"},
            }
        )
        print(report["final_report"])
        print(report["review_status"], report.get("critic_feedback", ""))
        print(MODEL, tracker.summary())
    finally:
        usage.current.reset(token)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--model", default=MODEL)
    mode.add_argument("--research", help="Run Deep Research on a public topic with Super VL")
    args = parser.parse_args()
    key = (os.getenv("NVIDIA_API_KEY") or getpass.getpass("NVIDIA API key (hidden): ")).strip()
    if not key:
        raise SystemExit("No key supplied.")
    try:
        if args.research:
            research(args.research, key)
            return
        with httpx.Client(timeout=45) as client:
            print(benchmark(client, key, args.model))
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    except (ValueError, httpx.HTTPError, KeyError, IndexError, TypeError):
        raise SystemExit("NVIDIA request failed or returned invalid output.") from None


if __name__ == "__main__":
    main()
