"""Bounded calls to Tavily and a keyless DuckDuckGo/Wikipedia fallback."""

import logging
import time

import httpx
from ddgs import DDGS

from app.config import settings
from app.tools.evidence import public_link

log = logging.getLogger(__name__)


def tavily_search(query, max_results, *, include_raw_content=False):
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
    rows = response.json()["results"]
    if not isinstance(rows, list):
        raise ValueError("Invalid search result list")
    return rows


def _normalize(rows):
    results = []
    for row in rows:
        href = row.get("href") or row.get("url") or ""
        body = row.get("body") or row.get("content") or ""
        if public_link(href) and body.strip():
            results.append({"title": row.get("title") or href, "href": href, "body": body[:1500]})
    return results


def web_search(query: str, max_results: int = 5) -> list[dict[str, str]]:
    if settings.tavily_api_key:
        try:
            results = _normalize(tavily_search(query, max_results))
            if results:
                return results
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            log.warning("Tavily search failed (%s)", type(exc).__name__)
    # Limit providers explicitly. A lookup failure never becomes a source.
    for attempt in range(2):
        if attempt:
            time.sleep(1)
        try:
            with DDGS(timeout=10) as search:
                raw = search.text(query, backend="duckduckgo,wikipedia", max_results=max_results)
            results = _normalize(raw)
            if results:
                return results
        except Exception as exc:
            log.warning("Public search failed (%s)", type(exc).__name__)
    return []
