"""Retrieve passages once. The writer synthesizes the original evidence directly."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

from app.config import settings
from app.state import AgentState
from app.tools.evidence import collect
from app.tools.paper_search import filter_relevant_papers, search_papers
from app.tools.web_search import web_search

# Space keyless search starts. Tavily runs concurrently.
_search_lock = threading.Lock()
_last_search_time = [0.0]
INTER_SEARCH_DELAY_SECONDS = 2
_NEEDS_THROTTLE = not bool(settings.tavily_api_key)


def _throttled_search(query: str, max_results: int = 5):
    if not _NEEDS_THROTTLE:
        return web_search(query, max_results=max_results)

    with _search_lock:
        wait = INTER_SEARCH_DELAY_SECONDS - (time.monotonic() - _last_search_time[0])
        if wait > 0:
            time.sleep(wait)
        # Space request starts without holding the lock during network I/O.
        _last_search_time[0] = time.monotonic()
    return web_search(query, max_results=max_results)


def _fetch_and_filter_papers(query: str) -> list:
    """Paper search + relevance gate as one unit (runs on a worker thread)."""
    papers = search_papers(query, max_results=10)
    if settings.enable_paper_relevance_filter:
        papers = filter_relevant_papers(query, papers, max_keep=6)
    return papers[:6]


def researcher_node(state: AgentState) -> dict:
    scope = state.get("options", {}).get("scope", "all")
    subtasks = [] if scope == "papers" else state["subtasks"]
    queries = list(dict.fromkeys(t["description"][:380] for t in subtasks))
    papers = [] if scope == "web" else state.get("papers")
    paper_future = None
    if state.get("revision_count"):
        # Search the original query once. Never send draft or review text to a search provider.
        queries = [] if scope == "papers" else [state["query"][:380]]
    with ThreadPoolExecutor(max_workers=min(6, len(queries) + 1)) as pool:
        if papers is None:
            paper_future = pool.submit(copy_context().run, _fetch_and_filter_papers, state["query"])
        futures = [pool.submit(_throttled_search, query) for query in queries]
        results = [future.result() for future in futures]
        if paper_future is not None:
            try:
                papers = paper_future.result()
            except Exception as exc:  # noqa: BLE001 -- never break research
                print(f"[researcher] paper search failed: {type(exc).__name__}", flush=True)
                papers = []
    records = [record for result in results for record in result]
    # Append new results after existing sources to preserve their citation IDs.
    previous = state.get("evidence", [])
    if previous:
        records = [{**s, "body": s["passage"]} for s in previous] + records
    evidence = collect(records if previous else papers + records)
    return {
        "sources": [s["url"] for s in evidence],
        "evidence": evidence,
        "papers": papers,
    }
