"""Generate a reproducible question bank and aggregate adjudicated human reviews."""

import argparse
import json
import math
from pathlib import Path
from statistics import mean

TOPICS = [
    "urban tree canopy and summer heat exposure",
    "four-day work weeks and staff retention",
    "congestion charging and air pollution",
    "later school start times and attendance",
    "rainwater harvesting and household water security",
    "electric buses and lifecycle emissions",
    "offshore wind farms and seabird populations",
    "remote working and city-centre retail activity",
    "library access and adult literacy",
    "heat pump installation and winter energy bills",
    "smart meters and residential electricity demand",
    "protected cycle lanes and injury rates",
    "open-access publishing and citation counts",
    "floodplain restoration and downstream flood risk",
    "digital payments and small business profitability",
    "green roofs and stormwater runoff",
    "school meals and student attainment",
    "public transit frequency and car ownership",
    "urban lighting and insect abundance",
    "coastal wetlands and storm damage",
]
QUESTIONS = [
    "What do primary studies show about {}? Distinguish correlation from causal evidence.",
    "Compare studies of {} that report different effects. Are the outcomes comparable?",
    "How have estimates of {} changed from before 2015 to 2020–2025? Flag missing periods.",
    "Is there enough evidence to make a global prediction about {} for 2040? Explain uncertainty.",
    "Which quantitative findings on {} can be replicated across regions? Report units and baselines.",
]


def bank():
    return [
        {"id": f"T{i:02d}Q{j}", "question": q.format(t)}
        for i, t in enumerate(TOPICS, 1)
        for j, q in enumerate(QUESTIONS, 1)
    ]


def score(records):
    ids = {q["id"] for q in bank()}
    seen = set()
    for row in records:
        if row["id"] not in ids or row["id"] in seen:
            raise ValueError("Unknown or duplicate question ID")
        seen.add(row["id"])
        for key in ("completed", "approved", "material_error"):
            if not isinstance(row[key], bool) and not (
                key == "material_error" and row[key] is None
            ):
                raise ValueError(key)
        if row["approved"] and not row["completed"]:
            raise ValueError("An incomplete run cannot be approved")
        for key in ("supported", "unsupported", "uncertain"):
            if type(row[key]) is not int or row[key] < 0:
                raise ValueError(key)
        for key in ("seconds", "usd"):
            if row[key] is not None and (not math.isfinite(row[key]) or row[key] < 0):
                raise ValueError(key)

    def ratio(a, b):
        return round(a / b, 4) if b else None

    approved = [r for r in records if r["approved"] and r["material_error"] is not None]
    timed = sorted(r["seconds"] for r in records if r["completed"] and r["seconds"] is not None)
    priced = [r["usd"] for r in records if r["usd"] is not None]
    yes, no, unsure = (
        sum(r[k] for r in records) for k in ("supported", "unsupported", "uncertain")
    )
    return dict(
        attempted=len(records),
        completed_rate=ratio(sum(r["completed"] for r in records), len(records)),
        judged_claims=yes + no,
        uncertain_claims=unsure,
        support_rate=ratio(yes, yes + no),
        unsupported_rate=ratio(no, yes + no),
        reviewed_approvals=len(approved),
        incorrect_approval_rate=ratio(sum(r["material_error"] for r in approved), len(approved)),
        timed_reports=len(timed),
        p95_seconds=timed[math.ceil(0.95 * len(timed)) - 1] if timed else None,
        priced_runs=len(priced),
        mean_usd=mean(priced) if priced else None,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            score(json.loads(args.reviews.read_text())) if args.reviews else bank(), indent=2
        )
    )
