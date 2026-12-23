"""Keep source IDs stable during a run. Model text never supplies a destination URL."""

import re
from urllib.parse import urlsplit

CITATION = re.compile(r"\[S(\d+)\]")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)\n]*\)|(?:https?://|www\.)[^\s<>]+", re.IGNORECASE)
NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?%?(?![\w%])")


def public_link(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return bool(
            parts.scheme in ("http", "https")
            and parts.hostname
            and not parts.username
            and not re.search(r"[\s<>()\\]", url)
        )
    except ValueError:
        return False


def collect(records):
    seen, passages, sources = set(), set(), []
    for record in records:
        url = (record.get("url") or record.get("href") or "").strip()
        text = (record.get("abstract") or record.get("body") or "").strip()
        if not text or not public_link(url) or url in seen:
            continue
        # Collapse verbatim syndicated snippets, but keep short ambiguous matches.
        fingerprint = " ".join(text[:1000].split())
        if len(fingerprint) >= 120 and fingerprint in passages:
            continue
        passages.add(fingerprint)
        seen.add(url)
        pdf = record.get("pdf_url") or ""
        sources.append(
            {
                "id": f"S{len(sources) + 1}",
                "url": url,
                "title": (record.get("title") or url)[:220],
                "passage": text[:1000],
                "pdf_url": pdf if public_link(pdf) else "",
                "year": record.get("year"),
                "authors": record.get("authors", [])[:6],
            }
        )
        if len(sources) == 24:
            break
    return sources


def source_block(sources):
    return "\n\n".join(
        f"[{s['id']}] {s['title']} {s['year'] or ''} {', '.join(s['authors'])}\n{s['passage']}"
        for s in sources
    )


def numbers(text):
    return {n.replace(",", "") for n in NUMBER.findall(text)}


def check_draft(draft, evidence):
    """Reject unregistered citations and require explicit attribution for each claim line."""
    registry = {s["id"]: s for s in evidence}
    problems = []
    if not evidence:
        problems.append("No usable passages were retrieved.")
    if LINK.search(draft) or re.search(r"(?m)^\s*\[.+?\]:|\]\s*\[([^\]S]+)\]", draft):
        problems.append("Replace custom links with retrieved source IDs.")
    draft = LINK.sub(lambda m: m.group(1) or "", draft)
    # Prevent author-supplied Markdown reference definitions or HTML from creating links.
    draft = re.sub(r"(?m)^\s*\[[^\n]+?\]:.*$", "", draft)
    draft = re.sub(r"<[^>\n]+>", "", draft)
    cited = set()

    def validate(m):
        key = "S" + m[1]
        if key not in registry:
            problems.append(f"Unknown source {key}.")
            return "(source unavailable)"
        cited.add(key)
        return m[0]

    draft = CITATION.sub(validate, draft).strip()
    claims = 0
    for line in draft.splitlines():
        line = re.sub(r"^\d+[.)]\s+", "", line.strip())
        if not line or line.startswith("#") or re.fullmatch(r"[-|: *]+", line):
            continue
        ids = ["S" + n for n in CITATION.findall(line)]
        if not re.search(r"\w", CITATION.sub("", line)):
            continue
        claims += 1
        if not ids:
            problems.append("Each claim needs an inline source ID.")
            continue
        reference = source_block([registry[key] for key in ids])
        if numbers(CITATION.sub("", line)) - numbers(reference):
            problems.append("A number is missing from its cited passages.")
    if not claims or not cited:
        problems.append("No supported claims could be checked.")
    return (
        draft or "The writer returned no readable claims.",
        list(dict.fromkeys(problems)),
        sorted(cited, key=lambda key: int(key[1:])),
    )


def render_citations(text, evidence):
    registry = {s["id"]: s["url"] for s in evidence}
    return CITATION.sub(lambda m: f"[S{m[1]}]({registry['S' + m[1]]})", text)


def relevant_sources(sources, query, *, keep=(), limit=5):
    """Always preserve explicit references. Fill remaining slots by word overlap."""
    terms = set(re.findall(r"\w{4,}", query.casefold()))

    def score(source):
        words = set(re.findall(r"\w{4,}", (source["title"] + " " + source["passage"]).casefold()))
        return (source["id"] in keep, len(words & terms))

    return sorted(sources, key=score, reverse=True)[: max(limit, len(keep))]


def writer_block(sources, query):
    """Keep every source ID. Compact long snippets at sentence boundaries for drafting only."""
    terms = set(re.findall(r"\w{4,}", query.casefold()))
    blocks = []
    for s in sources:
        text = s["passage"]
        if len(text) > 560:
            parts = re.split(r"(?<=[.!?])\s+", text)
            if len(parts) > 1:

                def score(i):
                    return len(terms.intersection(re.findall(r"\w{4,}", parts[i].casefold())))

                best = max(range(len(parts)), key=score)
                start = max(0, best - 1)
                text = " ".join(parts[start : best + 2])
        title = "" if s["title"].startswith(("http://", "https://")) else s["title"]
        blocks.append(source_block([{**s, "title": title, "passage": text}]))
    return "\n\n".join(blocks)
