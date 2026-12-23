"""
Researcher agent.

For every sub-task from the Planner, searches the web and asks the
LLM to summarize the findings, grounded in the retrieved snippets
(not the model's own memory). Runs again -- with the Critic's
feedback appended -- if a revision cycle was triggered.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

from app.config import settings
from app.state import AgentState
from app.tools.evidence import collect
from app.tools.llm import call_llm
from app.tools.paper_search import filter_relevant_papers, search_papers
from app.tools.web_search import web_search

SYSTEM_PROMPT = """You are a research agent. You are given a sub-question and \
several raw web search results (title, url, snippet). Write a concise, \
factual summary (4-6 sentences) that answers the sub-question using ONLY \
the information in the search results. If the results don't contain a \
clear answer, say so plainly instead of guessing. Do not fabricate facts."""

# Only DDG's free endpoint needs artificial spacing between requests --
# Tavily (used whenever a key is configured) doesn't have this problem,
# so we skip the throttle entirely in that case and let every sub-task's
# search run fully in parallel too, not just the LLM summarization step.
_search_lock = threading.Lock()
_last_search_time = [0.0]
INTER_SEARCH_DELAY_SECONDS = 2
_NEEDS_THROTTLE = not bool(settings.tavily_api_key)


def _throttled_search(query: str, max_results: int = 5):
    if not _NEEDS_THROTTLE:
        return web_search(query, max_results=max_results)

    with _search_lock:
        wait = INTER_SEARCH_DELAY_SECONDS - (time.time() - _last_search_time[0])
        if wait > 0:
            time.sleep(wait)
        results = web_search(query, max_results=max_results)
        _last_search_time[0] = time.time()
    return results


def _research_one(task: dict, feedback: str) -> dict:
    query = task["description"]
    if feedback:
        query = f"{query} (additional angle requested: {feedback})"[:380]

    results = _throttled_search(query[:380], max_results=5)
    results = [r for r in results if r.get("href") and r.get("body")]
    if not results:
        return {"note": "Search returned no usable results.", "records": []}
    snippet_block = "\n".join(f"- {r['title']}: {r['body']} ({r['href']})" for r in results)

    summary = call_llm(
        SYSTEM_PROMPT,
        f"Sub-question: {task['description']}\n\nSearch results:\n{snippet_block}",
    )

    return {
        "note": f"### {task['description']}\n{summary}",
        "records": results,
    }


def _fetch_and_filter_papers(query: str) -> list:
    """Paper search + relevance gate as one unit (runs on a worker thread)."""
    papers = search_papers(query, max_results=10)
    if settings.enable_paper_relevance_filter:
        papers = filter_relevant_papers(query, papers, max_keep=6)
    return papers[:6]


def researcher_node(state: AgentState) -> dict:
    scope = state.get("options", {}).get("scope", "all")
    subtasks = [] if scope == "papers" else state["subtasks"]
    feedback = state.get("critic_feedback", "")

    # Real-paper search runs ONCE per job on the original query (not per
    # sub-task, and not again on REVISE loops -- results are deterministic
    # for a given query, so re-fetching would just burn API calls).
    # The relevance gate drops API-ranking misses (e.g. a paper that only
    # matched a stray year in its title) before the Writer ever sees them.
    papers = [] if scope == "web" else state.get("papers")
    paper_future = None

    # Run all sub-tasks concurrently. Search calls stay throttled (via the
    # lock above) but LLM calls overlap, so total wall-clock time is close
    # to the SLOWEST single sub-task instead of the SUM of all of them.
    # Paper search rides on its own worker thread in the SAME pool, so it
    # overlaps with sub-task research instead of blocking before it --
    # this alone saves ~5-10s wall time per job.
    max_workers = min(6, (len(subtasks) or 1) + 1)
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        if papers is None:
            paper_future = pool.submit(copy_context().run, _fetch_and_filter_papers, state["query"])
        futures = [
            pool.submit(copy_context().run, _research_one, task, feedback) for task in subtasks
        ]
        results = [future.result() for future in futures]
        if paper_future is not None:
            try:
                papers = paper_future.result()
            except Exception as exc:  # noqa: BLE001 -- never break research
                print(f"[researcher] paper search failed: {type(exc).__name__}", flush=True)
                papers = []
    records = [record for result in results for record in result["records"]]
    evidence = collect(papers + records)
    return {
        "research_notes": [result["note"] for result in results],
        "sources": [s["url"] for s in evidence],
        "evidence": evidence,
        "papers": papers,
    }
