"""Sample public search results for verbatim text. Failed requests give no score."""

import html
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import httpx

from app.config import settings
from app.tools.evidence import public_link

MIN_SENTENCE_LEN = 40
MAX_SENTENCES = 6
DISCLAIMER = (
    "This sample covers up to six long sentences. A match can be a quotation. "
    "Searches can miss material on the public web and in private collections."
)


def _normalize(s):
    s = re.sub(r"\[\d+\]", "", s)
    return " ".join(s.casefold().replace("’", "'").split()).strip(' ."')


def _sample(text):
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\[\d+\]", "", text))
    return sorted(
        dict.fromkeys(s.strip() for s in sentences if len(s.strip()) >= MIN_SENTENCE_LEN),
        key=len,
        reverse=True,
    )[:MAX_SENTENCES]


def _wikipedia(sentence):
    response = httpx.get(
        "https://en.wikipedia.org/w/api.php",
        timeout=10,
        headers={"User-Agent": "ResearchAssistant/1.0 (web match)"},
        params={
            "action": "query",
            "list": "search",
            "format": "json",
            "srsearch": '"' + sentence[:240] + '"',
            "srlimit": 3,
        },
    )
    response.raise_for_status()
    rows = response.json()["query"]["search"]
    return [
        (
            "https://en.wikipedia.org/wiki/" + quote(r["title"].replace(" ", "_")),
            html.unescape(re.sub(r"<[^>]+>", "", r["snippet"])),
        )
        for r in rows
    ]


def _tavily(client, sentence, exact):
    query = sentence[:240]
    response = client.search(
        query=f'"{query}"' if exact else query, max_results=3, include_raw_content=True
    )
    return [
        (r["url"], (r.get("raw_content") or "") + "\n" + (r.get("content") or ""))
        for r in response["results"]
    ]


def _check_one(client, sentence):
    # Search a provider's text directly. Never request a model or search result URL.
    searches = [lambda: _wikipedia(sentence)]
    if client:
        searches.extend(
            [lambda: _tavily(client, sentence, True), lambda: _tavily(client, sentence, False)]
        )
    completed = 0
    for lookup in searches:
        try:
            rows = lookup()
            for url, body in rows:
                if public_link(url) and _normalize(sentence) in _normalize(body):
                    return True, url
            completed += 1
        except Exception:
            # Keep the remaining checks usable during a provider failure.
            continue
    return completed == len(searches), None


def check_plagiarism(text):
    if not text.strip():
        raise ValueError("Input text is empty.")
    sentences = _sample(text)
    result = dict(
        originality_score=None,
        risk_level="Unknown",
        suspicious_segments=[],
        sentences_checked=0,
        sentences_sampled=len(sentences),
        disclaimer=DISCLAIMER,
    )
    if not sentences:
        return dict(result, overall_summary="Include at least one sentence of 40 characters.")
    client = None
    if settings.tavily_api_key:
        from tavily import TavilyClient

        client = TavilyClient(api_key=settings.tavily_api_key)
    with ThreadPoolExecutor(max_workers=len(sentences)) as pool:
        checks = list(pool.map(lambda s: _check_one(client, s), sentences))
    checked = sum(ok for ok, url in checks)
    matched = [
        {
            "segment": sentence[:350],
            "sources": [url],
            "reason": "Matching text was found in this public source.",
        }
        for sentence, (_, url) in zip(sentences, checks)
        if url
    ]
    result.update(sentences_checked=checked, suspicious_segments=matched)
    if not checked:
        return dict(
            result, overall_summary="Check unavailable. Searches failed. Please try again later."
        )
    if checked != len(sentences) or not client:
        reason = "Only Wikipedia was searched." if not client else "Some searches failed."
        return dict(
            result, overall_summary=f"Partial check. {reason} {len(matched)} matches found."
        )
    ratio = len(matched) / checked
    return dict(
        result,
        originality_score=round(100 * (1 - ratio)),
        risk_level="High" if ratio >= 0.5 else "Medium" if matched else "Low",
        overall_summary=(
            f"{len(matched)} of {checked} sampled sentences matched public "
            "search results. The score measures unmatched samples only."
        ),
    )
