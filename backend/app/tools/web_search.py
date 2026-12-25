"""Bounded web retrieval with provenance preserved for relevance ranking."""

import logging
import time

import httpx
from ddgs import DDGS

from app.config import settings
from app.tools.evidence import public_link

log = logging.getLogger(__name__)


def tavily_search(query, max_results, *, include_raw_content=False):
    from app.usage import current
    if tracker := current.get():
        tracker.before_call("tavily")
    response = httpx.post(
        "https://api.tavily.com/search",
        headers={"Authorization": f"Bearer {settings.tavily_api_key}"},
        json={
            "query": query,
            "max_results": max_results,
            "include_raw_content": include_raw_content,
        },
        timeout=15,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("error") or payload.get("errors"):
        raise ValueError("Search provider returned an error")
    rows = payload["results"]
    if not isinstance(rows, list):
        raise ValueError("Invalid search result list")
    return rows


def _normalize(rows, provider="web", query=""):
    results = []
    for rank, row in enumerate(rows or []):
        if not isinstance(row, dict):
            continue
        href = row.get("href") or row.get("url") or ""
        body = row.get("body") or row.get("content") or row.get("raw_content") or ""
        if not isinstance(href, str) or not isinstance(body, str):
            continue
        if public_link(href) and body.strip():
            results.append(
                {
                    "title": str(row.get("title") or href)[:300],
                    "href": href,
                    "url": href,
                    "body": body[:3000],
                    "provider": provider,
                    "provider_rank": rank,
                    "provider_score": row.get("score"),
                    "published_date": row.get("published_date") or row.get("date") or "",
                    "authors": row.get("authors") or [],
                    "query": query,
                    "source_type": "web",
                }
            )
    return results


def web_search(query: str, max_results: int = 5, *, allow_fallback=True) -> list[dict]:
    """Return candidates only; relevance is decided by evidence selection."""
    if settings.tavily_api_key:
        try:
            results = _normalize(
                tavily_search(query, max_results), provider="tavily", query=query
            )
            if results:
                return results
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            log.warning("Tavily search failed (%s)", type(exc).__name__)
    if not allow_fallback:
        return []
    # DuckDuckGo only for research: Wikipedia word/entity pages caused the
    # dictionary-source regression when a malformed query reached search.
    for attempt in range(2):
        if attempt:
            time.sleep(1)
        try:
            with DDGS(timeout=10) as search:
                raw = search.text(query, backend="duckduckgo", max_results=max_results)
            results = _normalize(raw, provider="duckduckgo", query=query)
            if results:
                return results
        except Exception as exc:  # noqa: BLE001 -- provider failure is not evidence
            log.warning("Public search failed (%s)", type(exc).__name__)
    return []
