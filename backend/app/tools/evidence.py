"""Evidence registry, relevance selection, and deterministic draft checks.

Source IDs are assigned by the application. Model text never supplies a
destination URL. Retrieval candidates must pass a deterministic relevance
gate before they can be shown to the writer as evidence.
"""

import html
import ipaddress
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.tools.claim_context import context_issue
from app.tools.grounding import scope_issue
from app.tools.sections import empty_sections

CITATION = re.compile(r"\[S(\d+)\]", re.IGNORECASE)
CITATION_GROUP = re.compile(r"\[\s*S(\d+)(?:\s*[,;]\s*S(\d+))*\s*\]", re.IGNORECASE)
LINK = re.compile(r"!?\[([^]]*)\]\([^)\n]*\)|(?:https?://|www\.)[^\s<>]+", re.IGNORECASE)

STOPWORDS = {
    "a", "about", "above", "after", "again", "against", "all", "also", "am",
    "an", "and", "any", "are", "as", "at", "be", "because", "been", "before",
    "being", "below", "between", "both", "but", "by", "can", "could", "did",
    "do", "does", "doing", "down", "during", "each", "few", "for", "from",
    "further", "had", "has", "have", "having", "he", "her", "here", "hers",
    "him", "his", "how", "i", "if", "in", "into", "is", "it", "its", "just",
    "me", "more", "most", "my", "no", "nor", "not", "now", "of", "off", "on",
    "once", "only", "or", "other", "our", "out", "over", "own", "same", "she",
    "should", "so", "some", "such", "than", "that", "the", "their", "them",
    "then", "there", "these", "they", "this", "those", "through", "to", "too",
    "under", "until", "up", "very", "was", "we", "were", "what", "when",
    "where", "which", "while", "who", "whom", "why", "will", "with", "would",
    "you", "your", "research", "information", "search", "introduction",
    "conclusion", "sources", "source", "definition", "explain", "describe",
    "tell", "give", "please", "kya", "kaise", "kyon", "kyu", "hai", "hain",
    "ka", "ki", "ke", "ko", "me", "mein", "par", "se", "aur", "batao",
    "samjhao", "effect", "effects", "affect", "affecting", "impact",
}
SHORT_TERMS = {"ai", "ev", "ml", "o3", "co2", "n2o", "ch4", "uv", "ph"}
TRACKING_PARAMS = {
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid",
    "ref", "ref_src", "source", "campaign",
}
AUTHORITY_DOMAINS = {
    "iea.org", "energy.gov", "europa.eu", "acea.auto", "theicct.org", "bts.gov",
    "nasa.gov", "noaa.gov", "epa.gov", "who.int", "nih.gov", "cdc.gov",
    "unwater.org", "unesco.org", "fao.org", "un.org", "unicef.org", "wri.org", "ipcc.ch",
    "unep.org", "wmo.int", "worldbank.org", "imf.org", "oecd.org",
    "nature.com", "science.org", "pubmed.ncbi.nlm.nih.gov",
    "semanticscholar.org", "openalex.org", "arxiv.org", "crossref.org",
}
DICTIONARY_MARKERS = (
    "dictionary", "grammar", "thesaurus", "vocabulary", "english-grammar",
    "word meaning", "meaning of", "in a sentence", "pronunciation",
)


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.casefold()


def tokenize(text: str) -> list[str]:
    # Expand uppercase acronyms that otherwise disappear as English stopwords.
    text = re.sub(r"\bIT\b", "information technology", text or "")
    folded = _fold(text).replace("₃", "3").replace("₂", "2").replace("₄", "4")
    tokens = re.findall(r"[a-z0-9]+(?:[-'][a-z0-9]+)*|[\u0900-\u097f]+", folded)
    result = []
    for token in tokens:
        token = token.strip("-'")
        if not token or token in STOPWORDS:
            continue
        if len(token) < 3 and token not in SHORT_TERMS and not token.isdigit():
            continue
        # Light stemming so panels/panel and comparing/compare match.
        if len(token) > 5 and token.endswith("ies"):
            token = token[:-3] + "y"
        elif len(token) > 6 and token.endswith("ing"):
            token = token[:-3]
        elif len(token) > 5 and token.endswith("ed"):
            token = token[:-2]
        elif len(token) > 4 and token.endswith("es"):
            token = token[:-2]
        elif len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        if len(token) > 4 and token.endswith("e"):
            token = token[:-1]
        result.append(token)
    return result


def content_terms(text: str) -> set[str]:
    return set(tokenize(text))


def public_link(url: str) -> bool:
    try:
        parts = urlsplit(str(url or "").strip())
        host = (parts.hostname or "").casefold()
        if (
            parts.scheme not in ("http", "https")
            or not host
            or parts.path.casefold().endswith("undefined")
            or re.search(r"/([^/]+\.(?:php|aspx?|html?|pdf))/\1/?$", parts.path, re.IGNORECASE)
            or parts.username
            or parts.password
            or re.search(r"[\s<>()\\]", str(url))
            or host == "localhost"
            or host.endswith((".local", ".internal", ".lan"))
        ):
            return False
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return "." in host
        return address.is_global
    except ValueError:
        return False


def canonical_url(url: str) -> str:
    parts = urlsplit(str(url or "").strip())
    host = (parts.hostname or "").casefold().removeprefix("www.")
    try:
        port = parts.port
    except ValueError:
        port = None
    if port and not (
        (parts.scheme == "http" and port == 80)
        or (parts.scheme == "https" and port == 443)
    ):
        host = f"{host}:{port}"
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.casefold().startswith("utm_")
        and key.casefold() not in TRACKING_PARAMS
    ]
    return urlunsplit(("https", host, path, urlencode(sorted(query)), ""))


def _domain(url: str) -> str:
    return (urlsplit(url).hostname or "").casefold().removeprefix("www.")


def eligible_for_research(record):
    title, _, url = _record_text(record)
    host = _domain(url).rstrip(".")
    social = ("prezi.com", "slideshare.net", "slideplayer.com",
              "quora.com", "answers.yahoo.com", "linkedin.com", "facebook.com", "instagram.com", "tiktok.com",
              "substack.com", "twitter.com", "x.com", "reddit.com", "medium.com", "blogspot.com")
    return not (host.startswith(("blog.", "blogs.")) or any(host == s or host.endswith("." + s) for s in social)
                or re.search(r"/(?:opinion|op-eds?|blogs?|sponsored|advertorial|press-releases-paid)(?:/|$)", urlsplit(url).path, re.IGNORECASE)
                or re.match(r"^(?:opinion|op-ed|sponsored|advertorial|paid content)\s*[:|]", title, re.IGNORECASE))


def _authority(domain: str, record: dict) -> float:
    if domain in AUTHORITY_DOMAINS or any(
        domain.endswith("." + item) for item in AUTHORITY_DOMAINS
    ):
        return 1.0
    if domain.endswith((".gov", ".mil", ".edu", ".nic.in")) or re.search(r"\.(?:ac|gov|edu)\.[a-z]{2}$", domain):
        return 0.9
    if record.get("doi") or record.get("arxiv_id") or record.get("venue"):
        return 0.75
    if domain.endswith((".github.io", ".substack.com", ".wordpress.com")):
        return 0.15
    return 0.55 if domain.endswith(".org") else 0.35


def clean_passage(value):
    """Strip search-result markup while preserving inequalities and formulas."""
    text = html.unescape(str(value or ""))
    text = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?i)<sup>\s*(\d+(?:\s*,\s*\d+)+)\s*</sup>", r" [\1]", text)
    text = re.sub(r"(?i)<sup>([-+0-9]+)</sup>", lambda m: m[1].translate(
        str.maketrans("0123456789+-", "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207a\u207b")), text)
    text = re.sub(r"(?i)</?(?:sub|sup|b|strong|i|em|u|mark|span|a)\b[^>]*>", "", text)
    text = re.sub(r"</?[A-Za-z][\w:-]*(?:\s[^<>]*)?/?>", " ", text)
    text = re.sub(r"(?<!\S)#{1,6}(?=\s)", " ", text)
    return " ".join(text.split())


def _record_text(record: dict) -> tuple[str, str, str]:
    title = str(record.get("title") or "").strip()
    passage = str(
        record.get("abstract") or record.get("body") or record.get("passage") or ""
    ).strip()
    url = str(record.get("url") or record.get("href") or "").strip()
    return clean_passage(title), clean_passage(passage), url


def score_record(record: dict, query: str, angles=(), entities=()) -> dict:
    """Explainable heuristic ranking. Scores are not probabilities."""
    title, passage, url = _record_text(record)
    domain = _domain(url)
    query_terms = content_terms(query)
    angle_terms = set()
    for angle in angles or ():
        angle_terms.update(content_terms(angle))
    entity_terms = set()
    for entity in entities or ():
        entity_terms.update(content_terms(entity))
    wanted = query_terms | angle_terms | entity_terms
    title_terms = content_terms(title)
    all_terms = title_terms | content_terms(passage)

    def coverage(terms):
        return len(terms & all_terms) / len(terms) if terms else 0.0

    query_cov = coverage(query_terms)
    angle_cov = coverage(angle_terms)
    entity_cov = coverage(entity_terms)
    title_cov = len(wanted & title_terms) / max(1, len(wanted))
    folded_query = " ".join(tokenize(query))
    phrase = float(
        bool(
            folded_query
            and len(folded_query.split()) >= 2
            and folded_query in _fold(f"{title} {passage}")
        )
    )
    try:
        provider_signal = (
            max(0.0, min(1.0, float(record.get("provider_score"))))
            if record.get("provider_score") is not None
            else 0.0
        )
    except (TypeError, ValueError):
        provider_signal = 0.0
    rank = record.get("provider_rank")
    if isinstance(rank, int) and rank >= 0:
        provider_signal = max(provider_signal, 1.0 / (rank + 2))
    authority = _authority(domain, record)
    if "snapshot." in domain or domain.startswith("archive.") or "archived" in title.casefold():
        authority *= 0.4
    score = (
        0.42 * query_cov
        + 0.18 * angle_cov
        + 0.14 * entity_cov
        + 0.04 * title_cov + 0.08 * coverage(wanted)
        + 0.06 * phrase
        + 0.04 * provider_signal
        + 0.04 * authority + 0.15 * (authority - 0.35)
    )
    definition_intent = bool(
        re.search(r"\b(what is|what are|define|meaning of)\b", query, re.IGNORECASE)
    )
    dictionary_like = any(
        marker in _fold(f"{title} {domain} {url}") for marker in DICTIONARY_MARKERS
    )
    if dictionary_like and not definition_intent:
        score -= 0.45
    return {
        "score": round(max(0.0, min(1.0, score)), 4),
        "query_coverage": round(query_cov, 4),
        "angle_coverage": round(angle_cov, 4),
        "entity_coverage": round(entity_cov, 4),
        "authority": authority,
        "matched_terms": sorted(wanted & all_terms),
        "dictionary_like": dictionary_like,
    }


VEHICLE_TOPIC = re.compile(
    r"\b(?:phevs?|hevs?|evs?|hybrids?|electric (?:cars?|vehicles?))\b", re.IGNORECASE
)
ACCESSORIES = re.compile(
    r"\b(?:floor mats?|seat covers?|car covers?|accessories|cargo liners?|"
    r"replacement parts?|wiper blades?|phone holders?|key fobs?)\b", re.IGNORECASE
)


def _off_topic_product(query, title):
    return (VEHICLE_TOPIC.search(query) and not ACCESSORIES.search(query)
            and ACCESSORIES.search(title))


_GENERIC = content_terms(
    "compare comparison scope scoping future prospects outlook trends research papers review studies analysis impact "
    "opportunities challenges development latest current year data official career jobs market technology policy"
)


def topic_match(query, text):
    """Years and generic search modifiers cannot establish subject relevance."""
    anchors = {t for t in content_terms(query) - _GENERIC if not t.isdigit()}
    # Broad subject terms matter when no more specific topic remains.
    anchors -= {"sector", "field", "domain"}
    if not anchors:
        anchors = content_terms(query) & content_terms("jobs career market technology policy data")
    if not anchors:
        return True
    terms = content_terms(text)
    if anchors & {"agricultur", "agricultural"}:
        anchors.update({"agricultur", "agricultural", "farm", "crop", "agribusiness"})
    if anchors & {"job", "career"}:
        anchors.update(content_terms("employment occupations workforce hiring labour labor"))
    if "technology" in anchors:
        anchors.update(content_terms("tech software computing digital"))
    return bool(anchors & terms)


def _matches_focus(query, text):
    if not topic_match(query, text):
        return False
    # Distinguish upper-atmosphere depletion from surface air quality.
    if re.search(r"\b(ozone[- ]layer|stratospheric ozone|ozone depletion|ozone hole)\b", query, re.IGNORECASE):
        return bool(re.search(
            r"\b(ozone[- ]layer|stratospher\w*|ozone[- ]deplet\w*|ozone hole|depletion of ozone)\b",
            text, re.IGNORECASE,
        ))
    return True


def _is_relevant(scored: dict, query: str, entities=()) -> bool:
    terms = content_terms(query)
    if not terms:
        return False
    matched = set(scored["matched_terms"])
    if not matched:
        return False
    if scored["dictionary_like"] and not re.search(
        r"\b(what is|what are|define|meaning of)\b", query, re.IGNORECASE
    ):
        if scored["query_coverage"] < 0.75:
            return False
    if (
        len(terms) >= 3
        and len(matched & terms) < 2
        and not entities
        and scored["angle_coverage"] < 0.5
        and scored["score"] < 0.25
    ):
        return False
    return scored["score"] >= 0.16


def _shingles(text: str, size: int = 5) -> set[tuple[str, ...]]:
    words = tokenize(text)
    if len(words) < size:
        return {tuple(words)} if words else set()
    return {tuple(words[i : i + size]) for i in range(len(words) - size + 1)}


def _near_duplicate(left: str, right: str) -> bool:
    a, b = _shingles(left), _shingles(right)
    return bool(a and b and len(a & b) / len(a | b) >= 0.72)


def evidence_priority(source):
    """Prefer comparable first-party evidence without bypassing topic checks."""
    score = source["relevance_score"]
    authority = source.get("authority_score", 0)
    return score + 0.18 * authority + 0.06 * bool(source.get("doi") and source.get("source_type") == "paper")


def select_evidence(records, query=None, angles=(), entities=(), limit=24, *, enrich_pages=None):
    """Deduplicate, relevance-filter, rank, and assign stable source IDs."""
    originals = {}
    candidates = []
    metrics = {
        "retrieved": 0,
        "accepted": 0,
        "rejected": 0,
        "duplicates_removed": 0,
        "rejected_irrelevant": 0,
    }
    seen_urls, seen_titles, seen_ids = set(), set(), set()
    accepted_texts: list[str] = []
    if query:
        # Prefer the original institution or publication over a syndicated copy.
        def priority(r):
            if not isinstance(r, dict):
                return 0
            url = r.get("url") or r.get("href") or ""
            return _authority(_domain(url), r) if public_link(url) else 0

        records = sorted(records or [], key=priority, reverse=True)
    for record in records or []:
        if not isinstance(record, dict):
            metrics["rejected"] += 1
            continue
        metrics["retrieved"] += 1
        title, passage, url = _record_text(record)
        if not passage or not public_link(url):
            metrics["rejected"] += 1
            continue
        canon = canonical_url(url)
        title_key = " ".join(tokenize(title))
        doi = re.sub(
            r"^https?://(?:dx\.)?doi\.org/",
            "",
            str(record.get("doi") or "").casefold().strip(),
        )
        identity = doi or str(record.get("arxiv_id") or "").casefold().strip()
        if (
            canon in seen_urls
            or (title_key and title_key in seen_titles)
            or (identity and identity in seen_ids)
            or any(_near_duplicate(passage, old) for old in accepted_texts)
        ):
            metrics["duplicates_removed"] += 1
            continue
        scored = (
            score_record(record, query, angles, entities)
            if query
            else {
                "score": 0.0,
                "authority": _authority(_domain(url), record),
                "matched_terms": [],
                "dictionary_like": False,
            }
        )
        if query and _off_topic_product(query, title):
            metrics["rejected_irrelevant"] += 1
            metrics["rejected"] += 1
            continue
        if (query and not _matches_focus(query, title)
                and re.search(r"ground[- ]level ozone|tropospheric ozone", title, re.IGNORECASE)
                and not re.search(r"ground[- ]level|tropospher", query, re.IGNORECASE)):
            metrics["rejected_irrelevant"] += 1
            metrics["rejected"] += 1
            continue
        if query and (not _is_relevant(scored, query, entities)
                      or not _matches_focus(query, f"{title} {passage}")):
            metrics["rejected"] += 1
            metrics["rejected_irrelevant"] += 1
            continue
        originals[canon] = record
        seen_urls.add(canon)
        if title_key:
            seen_titles.add(title_key)
        if identity:
            seen_ids.add(identity)
        accepted_texts.append(passage)
        pdf = record.get("pdf_url") or ""
        candidates.append(
            {
                "url": url,
                "canonical_url": canon,
                "title": (title or url)[:220],
                "passage": passage[:1800],
                "pdf_url": pdf if public_link(pdf) else "",
                "year": record.get("year"),
                "authors": list(record.get("authors") or [])[:6],
                "domain": _domain(url),
                "provider": record.get("provider") or "",
                "query": record.get("query") or "",
                "angle_id": record.get("angle_id") or "",
                "source_type": record.get("source_type")
                or ("paper" if identity or record.get("venue") else "web"),
                "published_date": record.get("published_date") or "",
                "doi": doi,
                "venue": record.get("venue") or "",
                "relevance_score": scored["score"],
                "authority_score": scored["authority"],
            }
        )

    if query and enrich_pages:
        copies = [dict(row) for row in candidates]
        enrich_pages(copies, query, angles)
        for row, updated in zip(candidates, copies, strict=True):
            if updated["passage"] == row["passage"]:
                continue
            enriched = {**originals[row["canonical_url"]], "abstract": updated["passage"]}
            score = score_record(enriched, query, angles, entities)
            if (_is_relevant(score, query, entities)
                    and _matches_focus(query, updated["title"] + " " + updated["passage"])
                    and not any(_near_duplicate(updated["passage"], other["passage"])
                                for other in candidates if other is not row)):
                row.update(passage=updated["passage"], passage_origin="html",
                           relevance_score=score["score"], authority_score=score["authority"])
    if query:
        candidates.sort(key=evidence_priority, reverse=True)
        selected, domain_counts = [], {}
        for candidate in candidates:
            domain = candidate["domain"]
            if domain_counts.get(domain, 0) >= 2:
                continue
            selected.append(candidate)
            domain_counts[domain] = domain_counts.get(domain, 0) + 1
            if len(selected) >= limit:
                break
        if len(selected) < min(limit, len(candidates)):
            for candidate in candidates:
                if candidate not in selected:
                    selected.append(candidate)
                if len(selected) >= limit:
                    break
    else:
        selected = candidates[:limit]

    evidence = []
    for index, source in enumerate(selected, 1):
        evidence.append({**source, "id": f"S{index}"})
    metrics["accepted"] = len(evidence)
    metrics["domains"] = len({source["domain"] for source in evidence})
    return evidence, metrics


def collect(records, query=None, angles=(), entities=(), limit=24):
    evidence, _ = select_evidence(records, query, angles, entities, limit)
    return evidence


def publisher_key(url):
    host = (urlsplit(url or "").hostname or "").lower().rstrip(".")
    labels = host.split(".")
    return ".".join(
        labels[-3:] if host.endswith((".gov.uk", ".gov.in", ".ac.uk", ".com.au", ".edu.au", ".ac.in", ".co.uk", ".co.in", ".org.uk")) else labels[-2:]
    )


def assess_coverage(angles, evidence, query=""):
    angle_list = [str(angle).strip() for angle in (angles or []) if str(angle).strip()]
    if not angle_list and query:
        angle_list = [query]
    rows = []
    for index, angle in enumerate(angle_list):
        terms = content_terms(angle)
        supporting = []
        for source in evidence or []:
            source_terms = content_terms(
                f"{source.get('title', '')} {source.get('passage', '')}"
            )
            if not _matches_focus(query or angle, f"{source.get('title', '')} {source.get('passage', '')}"):
                continue
            overlap = len(terms & source_terms)
            if terms and overlap * 2 >= len(terms):
                supporting.append(source["id"])
        # Repeated pages from a single publisher do not constitute broad coverage.
        publishers = {publisher_key(s.get("url", "")) or s["id"]
                      for s in evidence if s["id"] in supporting}
        coverage = (
            "sufficient" if len(publishers) >= 2 else "partial" if supporting else "missing"
        )
        rows.append(
            {
                "angle_id": f"a{index + 1}",
                "question": angle,
                "supporting_source_ids": supporting,
                "publisher_count": len(publishers),
                "coverage": coverage,
                "conflicts": [],
                "missing_information": [] if supporting else [angle],
            }
        )
    if rows and all(row["coverage"] == "sufficient" for row in rows):
        overall = "sufficient"
    elif any(row["coverage"] in {"sufficient", "partial"} for row in rows):
        overall = "partial"
    else:
        overall = "insufficient"
    return {
        "research_angles": rows,
        "overall_coverage": overall,
        "requires_more_research": overall != "sufficient",
        "missing_angles": [
            row["question"] for row in rows if row["coverage"] == "missing"
        ],
    }


def _clean_source_text(text: str) -> str:
    return re.sub(r"\[S\d+\]", "[source]", str(text or ""), flags=re.IGNORECASE)


def source_block(sources, max_passage_chars=None):
    blocks = []
    for source in sources or []:
        authors = ", ".join(source.get("authors") or [])
        meta = " ".join(
            str(value) for value in (source.get("year") or "", authors) if value
        )
        if source.get("domain"):
            meta += f" | {source['domain']} | {source.get('source_type', 'web')}"
            if source.get("authority_score", 0) >= 0.75:
                meta += " | higher authority estimate"
        passage = _clean_source_text(source.get("passage", ""))
        if max_passage_chars:
            passage = passage[:max_passage_chars]
        blocks.append(
            f"[{source['id']}] {_clean_source_text(source.get('title', ''))} {meta}\n{passage}"
        )
    return "\n\n".join(blocks)


_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
    "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
    "november": 11, "december": 12, "jan": 1, "feb": 2, "mar": 3,
    "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
    "oct": 10, "nov": 11, "dec": 12,
}
_IDENTIFIER = re.compile(
    r"\b(?:CFC|HCFC|HFC|COVID|SARS-CoV|MERS-CoV|UV|ISO|IEEE|RFC|GPT|"
    r"Windows|Python|Java|Android|iOS)[-\s]?\d+(?:\.\d+)?\b",
    re.IGNORECASE,
)
_FORMULA = re.compile(
    r"\b(?:O3|O₃|CO2|CO₂|N2O|N₂O|H2O|H₂O|CH4|CH₄|NO2|NO₂|SO2|SO₂)\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(
    r"(?<![\w.])[-+−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    r"(?:[eE][-+]?\d+)?\s*(?:%|percent|per\s+cent)?(?![\w%])",
    re.IGNORECASE,
)
NUMBER = _NUMBER
_FRACTION = re.compile(r"(?<![\w.])(\d+)\s*/\s*(\d+)(?![\w.])")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_WRITTEN_DATE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(_MONTHS) + r")\s+(\d{4})\b|"
    r"\b(" + "|".join(_MONTHS) + r")\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b",
    re.IGNORECASE,
)


def _decimal_key(value: Decimal) -> str:
    return format(value.normalize(), "f")


def expand_periods(text):
    """Expand short calendar spans only in date contexts, never inside URLs or ISO dates."""
    def expand(m):
        start = int(m[1])
        stop = start // 100 * 100 + int(m[2])
        if stop < start:
            stop += 100
        return f"{start} to {stop}" if 0 < stop - start <= 50 else m[0]

    return re.sub(
        r"(?<![\w/.-])((?:19|20)\d{2})[-–—](\d{2})(?![\w/%-]|\.\w)"
        r"(?=\s+(?:decade|period|projection|outlook|years?|forecast|academic|season|cycle)\b"
        r"|(?<=\d{4}–\d{2})(?:\s|[.,;)]|$)|(?<=\d{4}-(?:1[3-9]|[2-9]\d))(?:\s|[.,;)]|$))",
        expand, text, flags=re.IGNORECASE,
    )


def _space_power_units(text):
    # Avoid treating the fractional or thousands component as a model ID.
    return re.sub(r"(?<![\w.])(\d+(?:,\d{3})*(?:\.\d+)?)(?=[kMGT]?Wh?\b)", r"\1 ", text)


def numbers(text):
    """Normalized quantities/dates; chemical/product identifiers excluded."""
    text = _space_power_units(expand_periods(str(text or ""))).replace("−", "-")
    found = set()
    for match in _ISO_DATE.finditer(text):
        try:
            found.add(
                "date:" + date(int(match[1]), int(match[2]), int(match[3])).isoformat()
            )
        except ValueError:
            pass
    text = _ISO_DATE.sub(" ", text)
    for match in _WRITTEN_DATE.finditer(text):
        try:
            if match[1]:
                value = date(int(match[3]), _MONTHS[match[2].casefold()], int(match[1]))
            else:
                value = date(int(match[6]), _MONTHS[match[4].casefold()], int(match[5]))
            found.add("date:" + value.isoformat())
        except (ValueError, KeyError):
            pass
    text = _WRITTEN_DATE.sub(" ", text)
    text = _FORMULA.sub(" ", _IDENTIFIER.sub(" ", text))
    for match in _FRACTION.finditer(text):
        try:
            found.add(_decimal_key(Decimal(match[1]) / Decimal(match[2])))
        except (InvalidOperation, ZeroDivisionError):
            pass
    text = _FRACTION.sub(" ", text)
    for raw in _NUMBER.findall(text):
        cleaned = raw.replace(",", "").strip()
        percent = bool(re.search(r"%|percent|per\s+cent", cleaned, re.IGNORECASE))
        cleaned = re.sub(r"\s*(?:%|percent|per\s+cent)$", "", cleaned, flags=re.IGNORECASE)
        try:
            found.add(_decimal_key(Decimal(cleaned)) + ("%" if percent else ""))
        except InvalidOperation:
            continue
    return found


_UNITS = {
    "thousand", "million", "billion", "trillion",
    "km", "kilometre", "kilometres", "kilometer", "kilometers", "mile", "miles",
    "m", "metre", "metres", "meter", "meters", "cm", "mm", "kg", "g", "mg",
    "litre", "litres", "liter", "liters", "ml", "second", "seconds", "minute",
    "minutes", "hour", "hours", "day", "days", "year", "years", "degree",
    "w", "kw", "mw", "gw", "tw", "wh", "kwh", "mwh", "gwh", "twh",
    "degrees", "celsius", "fahrenheit", "ppm", "ppb",
}
_UNIT_ALIASES = {
    "kilometres": "km", "kilometre": "km", "kilometers": "km",
    "kilometer": "km", "miles": "mile", "metres": "m", "metre": "m",
    "meters": "m", "meter": "m", "litres": "litre", "liters": "litre",
    "liter": "litre", "seconds": "second", "minutes": "minute",
    "hours": "hour", "days": "day", "years": "year", "degrees": "degree",
}


def _quantities(text):
    result = []
    pattern = re.compile(
        r"(?<![\w.])([-+−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?)"
        r"\s*([a-zA-Z°]+)?"
    )
    cleaned = _FORMULA.sub(" ", _IDENTIFIER.sub(" ", _space_power_units(str(text or ""))))
    for match in pattern.finditer(cleaned):
        unit = (match[2] or "").casefold()
        if unit not in _UNITS:
            continue
        try:
            value = _decimal_key(
                Decimal(match[1].replace(",", "").replace("−", "-"))
            )
        except InvalidOperation:
            continue
        result.append((value, _UNIT_ALIASES.get(unit, unit)))
    return result


def normalize_citations(text: str) -> str:
    def replace(match):
        ids = re.findall(r"S(\d+)", match.group(0), re.IGNORECASE)
        return "".join(dict.fromkeys(f"[S{int(number)}]" for number in ids))

    return CITATION_GROUP.sub(replace, str(text or ""))


def quote_supports(text, quote):
    """Necessary conditions for a verifier quote, never proof of correctness."""
    text = CITATION.sub("", text)
    return (not numbers(text) - numbers(quote)
            and not set(_quantities(text)) - set(_quantities(quote))
            and not projection_error(text, quote)
            and not context_issue(text, [quote], numbers, content_terms)
            and not scope_issue(text, [{"id": "quote", "passage": quote}], [])
            and len(content_terms(quote) & content_terms(text)) >= 2)


def unsupported_claim_ids(issues, quality):
    """Identify explicit failures. Inconclusive reviews and outages are not rejections."""
    rejected = {row["claim_id"] for row in quality.get("causal_checks", [])
                if row["verdict"] == "unsupported"}
    rejected.update(row["claim_id"] for row in quality.get("independent_checks", [])
                    if row["verdict"] == "contradicted")
    rejected.update(row["claim_id"] for row in quality.get("review_actions", [])
                    if row.get("claim_id") and row.get("type") == "unsupported_claim")
    for issue in issues:
        if match := re.match(r"A (?:number|unit) in claim (C\d+) ", issue):
            rejected.add(match[1])
        if any(marker in issue for marker in (
            "direct mechanism", "ranking a cause", "generalizes a sample", "reports a projection",
            "treats a proposal", "reverses a negative", "loses an upper bound", "loses a lower bound",
            "beyond the study design", "beyond the cited population", "contrary cost evidence",
            "full charging range",
            "swaps counts", "extends a finding", "assigns a percentage", "needs market figures", "needs a nonempty supporting passage",
        )):
            if match := re.match(r"Claim (C\d+) ", issue):
                rejected.add(match[1])
    return rejected


# Use identical sentence boundaries in the reviewer and the line-based editor.
# A citation may follow punctuation, so never split before a source ID.
_BOUNDARY = re.compile(
    r"(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bProf\.)(?<!\bFig\.)(?<!\b[A-Z]\.)"
    r"(?<!\be\.g\.)(?<!\bi\.e\.)(?<=[.!?\]])\s+(?=[A-Z0-9\"“])"
)
_STRUCTURED = re.compile(r"^\s*(?:[#|>]|[-*+]\s+|\d+[.)]\s+)")


def separate_claim_lines(draft: str) -> str:
    """Give each prose sentence an edit address without rewriting Markdown structures."""
    lines = []
    fence = ""
    for line in draft.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            if not fence:
                fence = stripped[:3]
            elif stripped.startswith(fence):
                fence = ""
            lines.append(line)
        elif fence or line.startswith(("    ", "\t")) or _STRUCTURED.match(line):
            lines.append(line)
        else:
            lines.extend(_BOUNDARY.split(line))
    return "\n".join(lines)


def extract_claims(draft: str):
    claims = []
    heading = ""
    paragraph = []
    first_line = 0

    def flush():
        if not paragraph:
            return
        text = " ".join(paragraph).strip()
        paragraph.clear()
        pieces = _BOUNDARY.split(text)
        for piece in pieces:
            piece = piece.strip()
            if piece:
                claims.append(
                    {
                        "claim_id": f"C{len(claims) + 1}",
                        "line": first_line,
                        "text": piece,
                        "heading": heading,
                        "source_ids": [
                            f"S{int(number)}" for number in CITATION.findall(piece)
                        ],
                    }
                )

    for line_number, raw_line in enumerate(str(draft or "").splitlines(), 1):
        line = raw_line.strip()
        if not line:
            flush()
            continue
        if line.startswith("#"):
            flush()
            heading = line.lstrip("#").strip()
            if heading:
                claims.append(
                    {
                        "claim_id": f"C{len(claims) + 1}",
                        "line": line_number,
                        "text": heading,
                        "heading": "",
                        "source_ids": [
                            f"S{int(number)}" for number in CITATION.findall(heading)
                        ],
                        "is_heading": True,
                    }
                )
            continue
        line = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)
        if re.fullmatch(r"[-|: *]+", line):
            flush()
            continue
        if not paragraph:
            first_line = line_number
        paragraph.append(line)
        if CITATION.search(line) or line.endswith((".", "!", "?")):
            flush()
    flush()
    return claims


def projection_error(text, passage):
    """Check the comparison period and scenario separately from numeric overlap."""
    text = expand_periods(text)
    years = set(re.findall(r"\b(?:19|20)\d{2}\b", text))
    if not years or not re.search(r"\d\s*(?:%|percent\b)", text, re.IGNORECASE):
        return ""
    # A publication date or the year of an unrelated forecast is not a baseline.
    # Only compare sentences containing this percentage.
    percent = r"\b(\d+(?:\.\d+)?)\s*(?:%|percent\b)"
    figures = set(re.findall(percent, text, re.IGNORECASE))
    related = " ".join(sentence for sentence in re.split(r"(?<=[.!?])\s+", passage)
                       if figures.intersection(re.findall(percent, sentence, re.IGNORECASE)))
    relative = re.search(
        r"\b(?:compared (?:to|with)|relative to|from|versus|vs\.?)\s+(?:the\s+)?"
        r"(?:current|present|today|now)\b", text, re.IGNORECASE)
    change = re.search(
        r"\b(?:increase|decrease|grow|growth|decline|rise|fall|drop|reduc|higher|lower)\w*\s+"
        r"(?:(?:of|by|about|around|nearly)\s+){0,2}\d+(?:\.\d+)?\s*(?:%|percent\b)"
        r"|\d+(?:\.\d+)?\s*(?:%|percent\b)\s+(?:increase|decrease|growth|decline|rise|fall|drop|reduction)\b",
        text, re.IGNORECASE)
    if len(years) < 2 and (relative or change):
        return "needs an explicit baseline year and target year for the percentage change."
    if re.search(r"business.as.usual|if current policies|baseline scenario", related, re.IGNORECASE):
        if not re.search(r"\b(if|assuming|scenario|under|unless)\b|business.as.usual", text, re.IGNORECASE):
            return "must state the projection scenario."
    return ""


# Only flag a contrast when the rest of the sentence is identical.
_CONTRASTS = (
    {"north", "south", "east", "west"},
    {"summer", "winter", "spring", "autumn"},
    {"bought", "borrowed", "sold", "rented", "lent", "donated"},
    {"before", "after"}, {"above", "below"}, {"increased", "decreased"},
    {"approved", "rejected"}, {"imports", "exports"}, {"higher", "lower"},
)


def changed_detail(text, passages):
    tokens = re.findall(r"\w+", CITATION.sub("", text).casefold())
    if len(tokens) < 4:
        return False
    conflict = False
    for passage in passages:
        for sentence in re.split(r"(?<=[.!?])\s+", passage):
            other = re.findall(r"\w+", sentence.casefold())
            if tokens == other:
                return False
            if len(tokens) != len(other):
                continue
            changes = [(a, b) for a, b in zip(tokens, other, strict=True) if a != b]
            if len(changes) == 1 and any(set(changes[0]) <= group for group in _CONTRASTS):
                conflict = True
    return conflict


def check_draft(draft, evidence, *, heading_only=False):
    """Reject unregistered citations and validate claims deterministically."""
    registry = {source["id"]: source for source in evidence or []}
    problems = []
    if not evidence:
        problems.append("No usable passages were retrieved.")
    draft = normalize_citations(draft)
    if LINK.search(draft) or re.search(r"(?m)^\s*\[.+?\]:|\]\s*\[([^]S]+)\]", draft):
        problems.append("Replace custom links with retrieved source IDs.")
    draft = LINK.sub(lambda match: match.group(1) or "", draft)
    draft = re.sub(r"(?m)^\s*\[[^\n]+?\]:.*$", "", draft)
    draft = re.sub(r"<[^>\n]+>", "", draft)
    cited = set()

    def validate(match):
        key = f"S{int(match[1])}"
        if key not in registry:
            problems.append(f"Unknown source {key}.")
            return "(source unavailable)"
        cited.add(key)
        return f"[{key}]"

    draft = CITATION.sub(validate, draft).strip()
    if not heading_only:
        for line, title in empty_sections(draft).items():
            problems.append(f"Empty section on line {line}: {title[:120]}.")
    factual_claims = 0
    seen_claims = set()
    prior = []
    for claim in extract_claims(draft):
        text = CITATION.sub("", claim["text"]).strip()
        if not re.search(r"\w", text):
            continue
        normalized = " ".join(text.casefold().split())
        if normalized and normalized in seen_claims and not claim.get("is_heading"):
            problems.append(f"Duplicate claim {claim['claim_id']}.")
        if claim.get("is_heading"):
            factual_heading = bool(
                numbers(re.sub(r"\b(?:19|20)\d{2}\b", "", text))
                or re.search(r"\b(?:will|reached|grew|declined|doubled|tripled|surged|"
                             r"peaked|exceeded|outpaced|overtook|projected|expected)\b", text, re.IGNORECASE)
                or re.search(
                    r"\b(caused|causes|increased|decreased|fell|rose|higher|lower|"
                    r"better|worse|because|due to)\b",
                    text,
                    re.IGNORECASE,
                )
            )
            if factual_heading and not claim["source_ids"]:
                problems.append(
                    f"Factual heading {claim['claim_id']} needs a source ID."
                )
            continue
        seen_claims.add(normalized)
        factual_claims += 1
        cid = claim["claim_id"]
        deadline = re.search(r"\bby\s+((?:19|20)\d{2})\b", text, re.IGNORECASE)
        if (deadline and int(deadline[1]) < date.today().year
                and re.search(r"\b(?:will|could be|may be|is projected to|is expected to)\b", text, re.IGNORECASE)
                and not re.search(r"\b(?:previously|forecasted|was projected|was expected|predicted|estimated that|projected that)\b", text, re.IGNORECASE)):
            problems.append(f"Claim {cid} presents a past deadline as future. Attribute the historical forecast or omit it.")
        if len(claim["source_ids"]) > 3:
            problems.append(f"Claim {cid} has excessive citations. Split it or cite only direct support.")
        terms = content_terms(text)
        # Flag for review only. Similar statements can have different qualifications.
        if len(terms) >= 7 or len(re.findall(r"\b(?:19|20)\d{2}\b", text)) >= 2:
            negative = bool(re.search(r"\b(no|not|never|without)\b", text, re.IGNORECASE))
            for other, words, values, negated in prior:
                if negative != negated:
                    continue
                years = {t for t in terms & words if re.fullmatch(r"(19|20)\d\d", t)}
                shared = words & terms
                if (len(shared) >= 6 and len(terms) >= 8 and values == numbers(text)
                        and {"contribut", "caus", "reduc", "increas", "decreas"} & shared
                        and len(shared) / min(len(words), len(terms)) >= 0.6):
                    problems.append(f"Claim {cid} may repeat the causal explanation in {other}. Distinguish the mechanisms.")
                    break
                if (len(years) >= 2 and values == numbers(text)
                        and len(shared - years) >= 3
                        and len(shared - years) / max(1, min(len(words - years), len(terms - years))) >= 0.75):
                    problems.append(f"Claim {cid} repeats dates from {other}. Consolidate projections or explain the difference.")
                    break
                if (len(terms) >= 7 and values == numbers(text) and len(words & terms) / min(len(words), len(terms)) >= 0.9
                        and len(words & terms) / len(words | terms) >= 0.65):
                    problems.append(f"Claim {cid} may repeat {other}. Merge or clarify the distinction.")
                    break
            prior.append((cid, terms, numbers(text), negative))
        ids = [key for key in claim["source_ids"] if key in registry]
        if not ids:
            problems.append(f"Claim {claim['claim_id']} needs an inline source ID.")
            continue
        for sid in ids:
            if registry[sid].get("link_status") == "missing":
                problems.append(f"Claim {cid} cites a missing page [{sid}]. Replace the source or omit the claim.")
        passages = [registry[k]["passage"] for k in ids]
        if changed_detail(text, passages):
            problems.append(f"Claim {cid} changes a key detail of its cited sentence. Check the original wording.")
        if context := context_issue(text, passages, numbers, content_terms):
            problems.append(f"Claim {cid} {context}")
        problem = scope_issue(text, [registry[key] for key in ids], registry.values())
        if problem:
            problems.append(f"Claim {cid} {problem}")
        reference = " ".join(str(registry[key].get("passage") or "") for key in ids)
        if numbers(text) and re.search(r"\bmarket (?:size|value|growth|revenue)\b", text, re.IGNORECASE):
            global_scope = re.search(r"\b(global|worldwide)\b", text, re.IGNORECASE)
            if not any(
                re.search(r"\b(market|revenue|sales)\b", passage, re.IGNORECASE)
                and (not global_scope or re.search(r"\b(global|worldwide|world)\b", passage, re.IGNORECASE))
                and not numbers(text) - numbers(passage)
                for passage in (registry[key]["passage"] for key in ids)
            ):
                problems.append(f"Claim {cid} needs market figures and geographic scope in the same passage.")
        if re.search(r"\d\s*(?:%|percent\b)", text, re.IGNORECASE):
            passages = [str(registry[k].get("passage") or "") for k in ids]
            complete = [p for p in passages if not numbers(text) - numbers(p)]
            if not complete:
                problems.append(f"Claim {cid} needs one passage containing all figures, or separate the statistics.")
            elif all(projection_error(text, p) for p in complete):
                problems.append(f"Claim {cid} {projection_error(text, complete[0])}")
        if (len(numbers(text)) > 1 and not re.search(r"\d\s*(?:%|percent\b)", text, re.IGNORECASE)
                and not re.search(r"\b(?:versus|vs|compared (?:to|with))\b", text, re.IGNORECASE)
                and all(numbers(text) - numbers(registry[k]["passage"]) for k in ids)):
            problems.append(f"Claim {cid} must split quantities drawn from different passages.")
        if numbers(text) - numbers(reference):
            problems.append(
                f"A number in claim {claim['claim_id']} is missing from its cited passages."
            )
        reference_quantities = set(_quantities(reference))
        for value, unit in _quantities(text):
            if (value, unit) not in reference_quantities and any(
                ref_value == value for ref_value, _ in reference_quantities
            ):
                problems.append(
                    f"A unit in claim {claim['claim_id']} differs from its cited passages."
                )
    if not heading_only and (not factual_claims or not cited):
        problems.append("No supported claims could be checked.")
    return (
        draft or "The writer returned no readable claims.",
        list(dict.fromkeys(problems)),
        sorted(cited, key=lambda key: int(key[1:])),
    )


def render_citations(text, evidence):
    registry = {source["id"]: source for source in evidence or []}

    def replace(match):
        key = f"S{int(match[1])}"
        if key not in registry:
            return "(source unavailable)"
        if registry[key].get("link_status") == "missing":
            return f"[{key}] (page unavailable)"
        return f"[{key}]({registry[key]['url']})"

    return CITATION.sub(replace, normalize_citations(text))


def relevant_sources(sources, query, *, keep=(), limit=5):
    """Preserve explicit references; fill only with relevant sources."""
    keep = set(keep or ())
    scored = []
    for source in sources or []:
        result = score_record(
            {
                "title": source.get("title", ""),
                "body": source.get("passage", ""),
                "url": source.get("url", ""),
            },
            query,
        )
        scored.append((source["id"] in keep, result["score"], source))
    selected = [source for _, _, source in scored if source["id"] in keep]
    for is_keep, score, source in sorted(
        scored, key=lambda item: item[1], reverse=True
    ):
        if is_keep or score < 0.08:
            continue
        selected.append(source)
        if len(selected) >= max(limit, len(keep)):
            break
    return selected[: max(limit, len(keep))]


def writer_block(sources, query, angles=()):
    """Query-aware evidence package preserving qualifiers and mechanisms."""
    terms = content_terms(query)
    for angle in angles or ():
        terms.update(content_terms(angle))
    blocks = []
    for source in sources or []:
        text = source.get("passage", "")
        if len(text) > 900:
            parts = re.split(r"(?<=[.!?])\s+", text)
            if len(parts) > 3:
                def sentence_score(index):
                    score = len(content_terms(parts[index]) & terms)
                    if re.search(
                        r"\b(not|no|never|however|although|limit|uncertain|"
                        r"conflict|because|mechanism)\b",
                        parts[index],
                        re.IGNORECASE,
                    ):
                        score += 1
                    if numbers(parts[index]):
                        score += 1
                    return score

                ranked = sorted(range(len(parts)), key=sentence_score, reverse=True)
                chosen = set(ranked[:4])
                best = ranked[0]
                chosen.update({max(0, best - 1), min(len(parts) - 1, best + 1)})
                # Preserve sentence order and mark gaps so separated findings
                # cannot masquerade as a contiguous quote.
                text = " ".join(("[...] " if index and index - 1 not in chosen else "") + parts[index]
                                for index in sorted(chosen))
        title = (
            ""
            if str(source.get("title", "")).startswith(("http://", "https://"))
            else source.get("title", "")
        )
        blocks.append(source_block([{**source, "title": title, "passage": text}]))
    return "\n\n".join(blocks)
