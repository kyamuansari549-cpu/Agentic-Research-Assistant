"""Exact, curated public report reuse. Never copy a user's saved metadata."""

import hashlib
import json
import logging
import re
import time
import uuid
from contextlib import contextmanager

from app import db
from app.config import settings
from app.tools.evidence import public_link
from app.tools.related import paper_link, public_papers

log = logging.getLogger(__name__)


def normalize(query):
    return " ".join(query.split()).removesuffix("?").rstrip()


def policy(query, options):
    if not settings.report_cache_enabled or set(options) != {"mode", "format", "scope"}:
        return None
    text = normalize(query)
    if not text or re.search(
        r"\b(today|yesterday|tomorrow|now|latest|current|recent|this|my|our|me)\b|@",
        text,
        re.IGNORECASE,
    ):
        return None
    for public, hours in settings.report_cache_public_questions.items():
        if normalize(public) == text and 0 < hours <= 2160:
            data = json.dumps(["papers-v1", settings.report_cache_version, text, options, hours], sort_keys=True)
            return hashlib.sha256(data.encode()).hexdigest(), hours * 3600
    return None


@contextmanager
def optional(cur):
    cur.execute("SAVEPOINT cache_op")
    try:
        yield
    except Exception as exc:
        cur.execute("ROLLBACK TO SAVEPOINT cache_op")
        log.warning("Cache operation skipped (%s)", type(exc).__name__)
    finally:
        cur.execute("RELEASE SAVEPOINT cache_op")


def snapshot(result):
    q = result["quality"]
    if (
        result.get("approved") is not True
        or result.get("review_status") != "approved"
        or result.get("coverage", {}).get("overall_coverage") != "sufficient"
        or q.get("draft_flags")
        or q.get("citation_issues") != 0
        or q.get("missing_angles")
        or (q.get("repair") or {}).get("pending")
        or any(c["verdict"] != "supported" for c in q["independent_checks"])
        or not result["final_report"].strip()
        or not result["cited"]
    ):
        return None
    evidence = [{k: s[k] for k in ("id", "title", "passage", "url")} for s in result["evidence"]]
    for item, source in zip(evidence, result["evidence"]):
        item["pdf_url"] = paper_link(source.get("pdf_url"))
    ids = {s["id"] for s in evidence}
    if not set(result["cited"]) <= ids or any(
        not public_link(s["url"])
        or not s["passage"]
        or re.search(r"[?&](token|key|signature|auth|access_token)=", s["url"], re.IGNORECASE)
        for s in evidence
    ):
        return None
    rows = []
    for c in q["claim_bindings"]:
        if c["conflicts"] or not c["sources"] or any(s["id"] not in ids for s in c["sources"]):
            return None
        refs = [{k: s[k] for k in ("id", "excerpt", "scope")} for s in c["sources"]]
        rows.append(
            dict(claim_id=c["claim_id"], line=c["line"], text=c["text"], conflicts=[], sources=refs)
        )
    if not rows or len(rows) != q["claims"]:
        return None
    chart = result.get("chart_path")
    if chart and not re.fullmatch(r"data:image/png;base64,[A-Za-z0-9+/=]+", chart):
        return None
    quality = {
        k: q[k] for k in ("claims", "citation_issues", "strong_source_count", "cited_sources")
    }
    quality["claim_bindings"] = rows
    quality["independent_checks"] = [{"verdict": c["verdict"]} for c in q["independent_checks"]]
    payload = dict(
        final_report=result["final_report"],
        chart_path=chart,
        chart_summary=result.get("chart_summary"),
        approved=True,
        review_status="approved",
        evidence=evidence,
        related_papers=public_papers(result.get("related_papers", [])),
        cited=result["cited"],
        coverage={"overall_coverage": "sufficient"},
        quality=quality,
        revision_count=result["revision_count"],
    )
    content = json.dumps(payload, ensure_ascii=False)
    if len(content.encode()) > 1_000_000 or re.search(
        r"[\w.+-]+@[\w.-]+\.\w+|https?://[^\s]+[?&](?:token|key|signature|auth|access_token)=",
        content,
        re.IGNORECASE,
    ):
        return None
    return content


def deliver(cur, job_id, user, query, options, key):
    started = time.monotonic()
    now = time.time()
    cur.execute(
        db.sql("""UPDATE report_cache SET hits=hits+1, accessed=?
        WHERE cache_key=? AND invalidated IS NULL AND expires>? AND version=?"""),
        (now, key, now, settings.report_cache_version),
    )
    if not cur.rowcount:
        return False
    cur.execute(db.sql("SELECT payload,generated FROM report_cache WHERE cache_key=?"), (key,))
    row = cur.fetchone()
    meta = json.loads(row["payload"])
    sanitized = snapshot(meta)
    if not sanitized:
        raise ValueError("Invalid cached review")
    meta = json.loads(sanitized)
    rid = uuid.uuid4().hex
    meta.update(
        options=options,
        delivery_type="cached",
        original_generated_at=row["generated"],
        served_at=now,
        cache_version=settings.report_cache_version,
        usage=dict(calls=0, tokens=0, seconds=round(time.monotonic() - started, 4), stages=[]),
    )
    db.insert_report(cur, rid, user, query, meta.pop("final_report"), meta.pop("chart_path"), meta)
    event = dict(agent="cache", status="completed", message="Loaded an eligible saved report")
    cur.execute(
        db.sql("""UPDATE research_jobs SET state='done',report_id=?,events=?,updated=?
        WHERE id=? AND user_id=? AND state IN ('queued','running')"""),
        (rid, json.dumps([event]), now, job_id, user),
    )
    if cur.rowcount != 1:
        raise ValueError("Job no longer available")
    return True


def store(cur, key, ttl, result, started):
    payload = snapshot(result)
    if not payload:
        return
    now = time.time()
    cur.execute(db.sql("DELETE FROM report_cache WHERE expires<=?"), (now,))
    cur.execute(
        db.sql("""INSERT INTO report_cache(cache_key,version,payload,generated,expires,accessed)
        VALUES(?,?,?,?,?,?) ON CONFLICT(cache_key) DO UPDATE SET
        payload=excluded.payload,generated=excluded.generated,expires=excluded.expires,
        accessed=excluded.accessed,flags=0,hits=0
        WHERE report_cache.invalidated IS NULL AND report_cache.generated < ?"""),
        (key, settings.report_cache_version, payload, now, now + ttl, now, started),
    )
    if not cur.rowcount:
        return
    cur.execute(
        db.sql("""DELETE FROM report_cache WHERE cache_key IN
        (SELECT cache_key FROM report_cache ORDER BY accessed DESC,cache_key LIMIT 2147483647 OFFSET ?)"""),
        (settings.report_cache_max_entries,),
    )
    result.update(
        cache_version=settings.report_cache_version,
        original_generated_at=now,
        delivery_type="fresh",
    )


def invalidate(key):
    with db.get_conn() as conn:
        conn.cursor().execute(
            db.sql("UPDATE report_cache SET invalidated=? WHERE cache_key=?"), (time.time(), key)
        )


def reserve(cur, key, owner, seconds):
    now = time.time()
    cur.execute(db.sql("DELETE FROM report_cache_locks WHERE deadline<=?"), (now,))
    cur.execute(
        db.sql("""INSERT INTO report_cache_locks VALUES(?,?,?)
        ON CONFLICT(cache_key) DO NOTHING"""),
        (key, owner, now + seconds),
    )
    return bool(cur.rowcount)
