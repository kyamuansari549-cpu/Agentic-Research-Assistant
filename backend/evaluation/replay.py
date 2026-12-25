"""Controlled offline draft replay. No provider calls or factuality scores."""
import json
import time
from statistics import median
from unittest.mock import patch

from app.agents import critic, writer

# Controlled examples, not real-world factual assertions.
CASES = [
    ("How are sodium-ion batteries changing electric vehicles?", "Sodium-ion batteries are generally cheaper than LFP", "Sodium-ion batteries are cheaper than LFP.", "Sodium-ion batteries do not undercut LFP in most applications at current lithium prices.", True),
    ("What charging speeds have been demonstrated?", "Cars reach full charge in 20 minutes", "Cars reach 80% charge in 20 minutes.", "", True),
    ("Do electric buses increase ridership?", "Electric buses caused ridership to increase", "Electric buses coincided with ridership growth without a control group.", "", True),
    ("What are the limits of solar storage?", "Storage costs fell by 42%", "Storage costs fell by 12%.", "", True),
    ("How does tutoring affect scores?", "Tutoring improves scores worldwide", "Tutoring improves scores in one city only.", "", True),
    ("How does wind power vary?", "Wind output varies by season", "Wind output varies by season.", "", False),
    ("What is a heat pump?", "Heat pumps transfer heat", "Heat pumps transfer heat.", "", False),
    ("What happens to battery range in winter?", "Range may fall in cold climates", "Range may fall in cold climates.", "", False),
    ("What does ozone absorb?", "Ozone absorbs ultraviolet light", "Ozone absorbs ultraviolet light.", "", False),
    ("What is water demand in cities?", "The survey covered 120 households", "The survey covered 120 households.", "", False),
]


def run(case):
    query, claim, passage, counter, unsafe = case
    sources = [dict(id=f"S{i}", title="Study", url=f"https://example.org/{i}", passage=text)
               for i, text in enumerate([passage, "Methods.", "Background.", "History.", counter or "Notes."], 1)]
    state = dict(query=query, evidence=sources, options={"mode": "deep"})
    prompts = []

    def respond(system, prompt, **kwargs):
        prompts.append(system + prompt)
        if kwargs["task"] == "writer":
            return claim + " [S1]."
        return '{"verdict":"APPROVE","issues":[]}'

    with patch.object(writer, "call_llm", respond), patch.object(critic, "call_llm", respond):
        start = time.perf_counter()
        state.update(writer.writer_node(state))
        state.update(critic.critic_node(state))
        ms = (time.perf_counter() - start) * 1000
    return dict(question=query, expected_review=unsafe, approved=state["approved"],
                correct=unsafe != state["approved"], unresolved=len(state["citation_issues"]),
                calls=len(prompts), ms=round(ms, 3)), prompts


def profile():
    import tiktoken
    enc = tiktoken.get_encoding("cl100k_base")
    rows = []
    for _ in range(3):
        for case in CASES:
            row, prompts = run(case)
            row["input_tokens_proxy"] = sum(len(enc.encode(p)) for p in prompts)
            rows.append(row)
    times = sorted(r["ms"] for r in rows)
    return dict(mode="mock, local processing only", median_ms=median(times), p95_ms=times[28],
                correct=sum(r["correct"] for r in rows), unresolved=sum(r["unresolved"] for r in rows),
                calls=sum(r["calls"] for r in rows), input_tokens_proxy=sum(r["input_tokens_proxy"] for r in rows),
                rows=rows)


if __name__ == "__main__":
    print(json.dumps(profile(), indent=2))
