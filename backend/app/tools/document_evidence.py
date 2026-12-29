"""Bounded extraction from high-ranking public HTML sources."""
import re
from concurrent.futures import ThreadPoolExecutor, wait
from html.parser import HTMLParser

from app.tools.evidence import content_terms, evidence_priority, numbers
from app.tools.link_check import _probe
from app.usage import current

_pool = ThreadPoolExecutor(max_workers=4)


class Article(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"nav", "script", "style", "footer", "noscript", "aside"}:
            self.skip += 1
        elif not self.skip and tag in {"p", "li", "tr", "h1", "h2", "h3", "br", "div"}:
            self.parts.append("\n")
        elif not self.skip and tag in {"td", "th"}:
            self.parts.append(" | ")

    def handle_endtag(self, tag):
        if tag in {"nav", "script", "style", "footer", "noscript", "aside"}:
            self.skip = max(0, self.skip - 1)
        elif tag in {"p", "li", "tr", "div"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(re.sub(r"\s+", " ", data))


def passages(html, query, angles):
    article = Article()
    article.feed(html)
    primary = content_terms(query)
    wanted = primary.union(*(content_terms(a) for a in angles))
    ranked = []
    for i, line in enumerate("".join(article.parts).splitlines()):
        line = line.strip()
        if not 65 <= len(line) <= 1600 or line.startswith("|"):
            continue  # never interpret a table row without its headers
        words = content_terms(line)
        overlap = words & wanted
        if not words & primary or len(overlap) < min(2, len(wanted)):
            continue
        score = len(words & primary) + len(overlap) + min(3, len(numbers(line)))
        ranked.append((score, i, line))
    chosen = {}
    for _, i, line in sorted(ranked, reverse=True):
        if line not in chosen.values() and sum(map(len, chosen.values())) + len(line) < 1750:
            chosen[i] = line
        if len(chosen) == 4:
            break
    return " [...] ".join(chosen[i] for i in sorted(chosen))


def _read(url):
    document = []
    _probe(url, redirects_left=1, document=document)
    return document[0] if document else ""


def enrich(evidence, query, angles):
    candidates = [s for s in evidence if s.get("source_type") == "web"
                  and s.get("provider") in {"duckduckgo", "brave", "yahoo,brave", "Yahoo / Brave", "tavily"}
                  and s.get("authority_score", 0) >= 0.75 and not s["url"].lower().endswith(".pdf")]
    job = current.get()
    cache = job.page_fetches if job else {}
    tasks = {}
    for row in sorted(candidates, key=evidence_priority, reverse=True)[:4]:
        url = row["url"]
        # Keep in-flight and failed attempts too. A later round may have
        # different research angles, so cache the page, not the extraction.
        if url not in cache:
            cache[url] = _pool.submit(_read, url)
        tasks.setdefault(cache[url], []).append(row)
    done, pending = wait(tasks, timeout=4)
    for task in pending:
        task.cancel()
    for task in done:
        if task.cancelled() or task.exception() or not task.result():
            continue
        try:
            text = passages(task.result(), query, angles)
        except (ValueError, AssertionError):
            continue
        for row in tasks[task]:
            if text and len(text) > len(row["passage"]):
                row.update(passage=text, passage_origin="html")
