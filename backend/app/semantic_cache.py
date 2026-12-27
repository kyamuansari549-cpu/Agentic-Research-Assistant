"""Phase 2 semantic report cache: similar-question reuse of approved reports.

Safety model (see phase2 plan): semantic reuse is opt-in
(REPORT_CACHE_SEMANTIC), shadow-first (REPORT_CACHE_SEMANTIC_SHADOW defaults
true: log would-hits, always serve fresh), and every guard must pass before a
hit is served. Any failure anywhere returns None/False so research is never
blocked by the cache. Exact-match behavior in report_cache.py is unchanged.
"""

import hashlib
import json
import logging
import math
import re
import time

import httpx

from app import db, report_cache
from app.config import settings

log = logging.getLogger(__name__)

_PERSONAL = re.compile(
    r"\b(my|mine|i|me|we|our|mera|meri|mere|mujhe|hamara|hamari)\b|@",
    re.IGNORECASE,
)
# Strongly time-relative wording: the answer changes with the clock, so these
# questions are never stored and never served from cache.
_TIME_RELATIVE = re.compile(
    r"\b(today|yesterday|tomorrow|tonight|now|latest|current|currently|recent|recently|"
    r"this (week|month|year)|breaking|live score|weather)\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?%?")
_MONTHS = {
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
}
_NEWS = re.compile(r"\b(news|election|stock|share price|price of|match|tournament|war|launch date)\b", re.IGNORECASE)
_TECH = re.compile(
    r"\b(iphone|android|software|app|model|gpu|cpu|chip|battery|electric vehicle|ev|"
    r"language models?|ai|smartphone|laptop|version)\b",
    re.IGNORECASE,
)
_HISTORY = re.compile(
    r"\b(history|historical|ancient|century|empire|definition|define|what is|who was|"
    r"when did|origin of|invented)\b",
    re.IGNORECASE,
)

TTL_SECONDS = {
    "news": 1 * 86400,
    "tech": 7 * 86400,
    "science": 30 * 86400,
    "history": 90 * 86400,
}


def normalize_question(query):
    text = " ".join((query or "").split()).removesuffix("?").rstrip()
    return text


def is_personal(query):
    return bool(_PERSONAL.search(query or ""))


def is_time_relative(query):
    return bool(_TIME_RELATIVE.search(query or ""))


def extract_numbers(query):
    """Numbers/dates that must match exactly between two questions.

    '2024' vs '2025' or '5 km' vs '10 km' must never be a cache hit, however
    similar the wording. Month names count as date tokens too.
    """
    found = set()
    for raw in _NUMBER.findall(query or ""):
        cleaned = raw.replace(",", "").rstrip("%")
        try:
            value = float(cleaned)
        except ValueError:
            continue
        found.add(str(int(value)) if value == int(value) else repr(value))
        if raw.endswith("%"):
            found.add(cleaned + "%")
    words = set(re.findall(r"[a-z]+", (query or "").lower()))
    found |= words & _MONTHS
    return found


def extract_entities(query):
    """Capitalized words/acronyms as a cheap entity proxy (no planner here).

    Sentence-initial word is skipped since every question capitalizes it.
    """
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9&.-]*", query or "")
    entities = set()
    for token in tokens[1:]:
        if token[:1].isupper() or (len(token) > 1 and token.isupper()):
            entities.add(token.lower().strip(".-"))
    return entities


def ttl_class(query):
    """(class name, ttl seconds) by keyword rules; science is the default."""
    text = query or ""
    if _NEWS.search(text):
        name = "news"
    elif _HISTORY.search(text):
        name = "history"
    elif _TECH.search(text):
        name = "tech"
    else:
        name = "science"
    return name, TTL_SECONDS[name]


def guards_pass(incoming, stored):
    """All non-similarity guards between an incoming and a stored question."""
    if is_personal(incoming) or is_personal(stored):
        return False
    if is_time_relative(incoming) or is_time_relative(stored):
        return False
    if extract_numbers(incoming) != extract_numbers(stored):
        return False
    incoming_entities, stored_entities = extract_entities(incoming), extract_entities(stored)
    if incoming_entities and stored_entities and incoming_entities != stored_entities:
        return False
    return True


def eligible(query, options):
    """Whether this question may use the semantic cache at all."""
    if not settings.report_cache_semantic:
        return False
    if set(options or {}) != {"mode", "format", "scope"}:
        return False
    text = normalize_question(query)
    if not text or is_personal(text) or is_time_relative(text):
        return False
    return True


def cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if not norm_a or not norm_b:
        return 0.0
    return dot / (norm_a * norm_b)


def embed(text):
    """Cloudflare Workers AI embedding, or None on any failure.

    Never raises: the cache is an optional path and must not block research.
    """
    account = settings.cloudflare_account_id.strip()
    token = settings.cloudflare_api_token.strip()
    if not account or not token or not text:
        return None
    model = settings.report_cache_embedding_model.strip()
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"
    try:
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {token}"},
            json={"text": text},
            timeout=httpx.Timeout(10.0, connect=4.0),
        )
        if resp.status_code != 200:
            log.warning("Semantic cache embedding HTTP %s", resp.status_code)
            return None
        data = resp.json()
        vector = data["result"]["data"][0]
        vector = [float(v) for v in vector]
        return vector or None
    except Exception as exc:  # transport, JSON shape, anything: skip cache
        log.warning("Semantic cache embedding skipped (%s)", type(exc).__name__)
        return None


def semantic_key(query, options):
    data = json.dumps(
        ["semantic-v1", settings.report_cache_version, normalize_question(query).lower(), options],
        sort_keys=True,
    )
    return hashlib.sha256(data.encode()).hexdigest()


def find_hit(query, options):
    """Best semantic candidate as (cache_key, score, matched_question) or None.

    Opens its own short connection; call before holding a job transaction so
    the embedding network call never holds a DB write lock.
    """
    if not eligible(query, options):
        return None
    vector = embed(normalize_question(query))
    if not vector:
        return None
    now = time.time()
    try:
        with db.get_conn() as conn:
            cur = conn.cursor()
            cur.execute(
                db.sql("""SELECT cache_key, question_text, embedding, options
                FROM report_cache
                WHERE embedding IS NOT NULL AND question_text IS NOT NULL
                AND invalidated IS NULL AND expires > ? AND version = ?
                ORDER BY accessed DESC LIMIT ?"""),
                (now, settings.report_cache_version, settings.report_cache_max_entries),
            )
            rows = cur.fetchall()
    except Exception as exc:
        log.warning("Semantic cache lookup skipped (%s)", type(exc).__name__)
        return None
    best = None
    for row in rows:
        try:
            if json.loads(row["options"] or "{}") != options:
                continue
            stored_question = row["question_text"]
            if not guards_pass(query, stored_question):
                continue
            score = cosine(vector, json.loads(row["embedding"]))
        except Exception:
            continue
        if score >= settings.report_cache_semantic_threshold and (best is None or score > best[1]):
            best = (row["cache_key"], score, stored_question)
    return best


def prepare_embedding(query, options):
    """Embedding for the write path, computed outside any DB transaction."""
    if not eligible(query, options):
        return None
    return embed(normalize_question(query))


def store(cur, query, options, result, started, vector, exact_key=None):
    """Persist an approved report for semantic reuse.

    Reuses report_cache.snapshot(), so only approved, sufficient-coverage,
    citation-clean reports are ever stored. When the exact cache already
    stored this report (exact_key), annotate that row instead of duplicating
    the payload under a second key.
    """
    if not vector:
        return
    payload = report_cache.snapshot(result)
    if not payload:
        return
    now = time.time()
    name, ttl = ttl_class(query)
    embedding = json.dumps(vector)
    question = normalize_question(query)
    options_json = json.dumps(options, sort_keys=True)
    if exact_key:
        cur.execute(
            db.sql("""UPDATE report_cache
            SET question_text=?, embedding=?, ttl_class=?, options=?
            WHERE cache_key=? AND invalidated IS NULL"""),
            (question, embedding, name, options_json, exact_key),
        )
        if cur.rowcount:
            return
    key = semantic_key(query, options)
    cur.execute(db.sql("DELETE FROM report_cache WHERE expires<=?"), (now,))
    cur.execute(
        db.sql("""INSERT INTO report_cache
        (cache_key,version,payload,generated,expires,accessed,question_text,embedding,ttl_class,options)
        VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(cache_key) DO UPDATE SET
        payload=excluded.payload,generated=excluded.generated,expires=excluded.expires,
        accessed=excluded.accessed,flags=0,hits=0,question_text=excluded.question_text,
        embedding=excluded.embedding,ttl_class=excluded.ttl_class,options=excluded.options
        WHERE report_cache.invalidated IS NULL AND report_cache.generated < ?"""),
        (key, settings.report_cache_version, payload, now, now + ttl, now,
         question, embedding, name, options_json, started),
    )
    if not cur.rowcount:
        return
    cur.execute(
        db.sql("""DELETE FROM report_cache WHERE cache_key IN
        (SELECT cache_key FROM report_cache ORDER BY accessed DESC,cache_key LIMIT 2147483647 OFFSET ?)"""),
        (settings.report_cache_max_entries,),
    )
    result.setdefault("cache_version", settings.report_cache_version)
    result.setdefault("original_generated_at", now)
    result.setdefault("delivery_type", "fresh")
