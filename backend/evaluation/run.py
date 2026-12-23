"""Offline attribution checks, or an opt-in paired evaluation with fixed retrieval."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

from app import usage
from app.agents import researcher, writer
from app.config import settings
from app.graph import research_graph
from app.tools.evidence import check_draft, collect

CASES = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))


def records(case):
    return [
        {"title": f"Fixture {i}", "href": f"https://example.test/{i}", "body": passage}
        for i, passage in enumerate(case["passages"], 1)
    ]


def offline():
    checks = 0
    for case in CASES:
        sources = collect(records(case))
        for key in ("expected", "bad"):
            _, issues, _ = check_draft(case[key], sources)
            if bool(issues) != (key == "bad"):
                raise SystemExit(f"Unexpected result for {case['question']} / {key} / {issues}")
            checks += 1
    print(f"{checks}/{checks} fixed citation cases passed. No model calls were made.")


def compare(case, pipeline):
    sample = records(case)
    tracker = usage.Usage()
    token = usage.current.set(tracker)
    try:
        if pipeline:
            with (
                patch.object(researcher, "_throttled_search", return_value=sample),
                patch.object(researcher, "_fetch_and_filter_papers", return_value=[]),
            ):
                state = research_graph.invoke({"query": case["question"], "job_id": "evaluation"})
        else:
            state = writer.writer_node({"query": case["question"], "evidence": collect(sample)})
        return {
            "answer": state["draft_report"],
            "citation_issues": state["citation_issues"],
            "cited": state["cited"],
            "review": state.get("review_status"),
            **tracker.summary(),
        }
    finally:
        usage.current.reset(token)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--compare-live",
        type=Path,
        metavar="OUTPUT_JSON",
        help="Use metered model APIs on the fixed examples and write both reports.",
    )
    args = parser.parse_args()
    offline()
    if args.compare_live:
        if not settings.groq_api_key:
            parser.error("GROQ_API_KEY is required for the paired model evaluation.")
        results = []
        with args.compare_live.open("x", encoding="utf-8") as output:
            for case in CASES:
                results.append(
                    {
                        "question": case["question"],
                        "passages": case["passages"],
                        "reference": case["expected"],
                        "single_call": compare(case, False),
                        "with_review": compare(case, True),
                    }
                )
            json.dump(results, output, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
