"""Public presentation fields for related literature, separate from cited evidence."""
import re
from urllib.parse import urlsplit

from app.tools.evidence import public_link, select_evidence


def paper_link(url):
    if not url or not public_link(url):
        return ""
    parts = urlsplit(url)
    if parts.query or parts.fragment:
        return ""
    if parts.hostname in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
        return "https://arxiv.org" + parts.path
    return url if parts.scheme == "https" else ""


def public_papers(records):
    rows = []
    for paper in records:
        url = paper_link(paper.get("url"))
        if not url or not paper.get("title"):
            continue
        pdf = paper_link(paper.get("pdf_url"))
        if not pdf and re.fullmatch(r"https://arxiv.org/abs/\d{4}\.\d{4,5}(?:v\d+)?", url):
            pdf = url.replace("/abs/", "/pdf/")
        count = paper.get("citations")
        rows.append(dict(title=paper["title"][:220], url=url, pdf_url=pdf if pdf != url else "",
                         authors=[a[:100] for a in (paper.get("authors") or [])[:6] if isinstance(a, str)],
                         year=paper.get("year"), excerpt=paper.get("excerpt", "")[:340],
                         citations=count if isinstance(count, int) and count > 0 else None))
    return rows[:10]


def related_papers(state):
    if state.get("options", {}).get("scope") == "web":
        return []
    records = state.get("papers") or []
    selected, _ = select_evidence(records, query=state.get("query"), limit=10)
    counts = {r.get("url"): r.get("citations") for r in records if isinstance(r, dict)}
    return public_papers([dict(p, excerpt=p["passage"], citations=counts.get(p["url"])) for p in selected])
