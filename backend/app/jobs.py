"""Durable job queue. An SSE reader never owns or restarts an agent run."""

import asyncio
import json
import logging
import time
import uuid

from fastapi import HTTPException

from app import db, report_cache, semantic_cache, usage
from app.config import settings
from app.graph import research_graph

log = logging.getLogger(__name__)
STEP_TIMEOUT = 150
LEASE_SECONDS = STEP_TIMEOUT + 90
MESSAGES = {
    "planner": "Planned the research questions",
    "researcher": "Gathered and compared source passages",
    "coder": "Checked the data for chart opportunities",
    "writer": "Drafted the report",
    "critic": "Reviewed claims against retrieved passages",
    "finalize": "Finished the review",
}


def enqueue(user_id, query, options=None, *, force_refresh=False):
    job_id, now = uuid.uuid4().hex, time.time()
    # Semantic candidate is resolved before opening the job transaction so
    # the embedding network call never holds a DB write lock. Exact cache
    # is still tried first below; this is only the fallback.
    semantic_hit = None if force_refresh else semantic_cache.find_hit(query, options or {})
    with db.get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            db.sql(
                "DELETE FROM research_jobs WHERE updated < ? AND state IN ('done','failed','cancelled')"
            ),
            (now - 86400,),
        )
        cur.execute(
            db.sql(
                "SELECT COUNT(*) AS n FROM research_jobs WHERE user_id=? AND state IN ('queued','running')"
            ),
            (user_id,),
        )
        if cur.fetchone()["n"] >= 3:
            raise HTTPException(429, "Finish or stop an active report before starting another.")
        cur.execute(
            db.sql("""INSERT INTO research_jobs
            (id,user_id,query,state,events,created,updated,options) VALUES (?,?,?,'queued','[]',?,?,?)"""),
            (job_id, user_id, query, now, now, json.dumps(dict(options or {}, _refresh=True) if force_refresh else options or {})),
        )
        rule = report_cache.policy(query, options or {})
        delivered = False
        if rule and not force_refresh:
            with report_cache.optional(cur):
                delivered = report_cache.deliver(cur, job_id, user_id, query, options, rule[0])
        if semantic_hit and not delivered and not force_refresh:
            key, score, matched = semantic_hit
            if settings.report_cache_semantic_shadow:
                log.info(
                    "Semantic cache shadow would-hit score=%.4f matched=%r query=%r",
                    score, matched, query,
                )
            else:
                with report_cache.optional(cur):
                    if report_cache.deliver(cur, job_id, user_id, query, options, key):
                        log.info(
                            "Semantic cache hit score=%.4f matched=%r query=%r",
                            score, matched, query,
                        )
    return job_id


def read(job_id, user_id):
    with db.get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            db.sql("SELECT * FROM research_jobs WHERE id=? AND user_id=?"), (job_id, user_id)
        )
        row = cur.fetchone()
        return dict(row) if row else None


def cancel(job_id, user_id):
    with db.get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            db.sql("""UPDATE research_jobs SET state='cancelled', updated=?
            WHERE id=? AND user_id=? AND state IN ('queued','running')"""),
            (time.time(), job_id, user_id),
        )
        cancelled = cur.rowcount == 1
        if cancelled and settings.report_cache_coalescing:
            with report_cache.optional(cur):
                cur.execute(db.sql("""DELETE FROM report_cache_locks WHERE owner IN
                    (SELECT owner FROM research_jobs WHERE id=? AND user_id=?)"""), (job_id, user_id))
        return cancelled


def claim(*, worker_poll=False):
    now, owner = time.time(), uuid.uuid4().hex
    available = "((state='queued' AND updated<=?) OR (state='running' AND updated < ?))"
    with db.get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            db.sql(
                "SELECT id,user_id,query,options,created FROM research_jobs WHERE "
                + available
                + " ORDER BY created LIMIT 1"
            ),
            (now, now - LEASE_SECONDS),
        )
        row = cur.fetchone()
        if not row:
            return None
        cur.execute(
            db.sql(
                "UPDATE research_jobs SET owner=?, updated=?, state='running', events='[]' "
                "WHERE id=? AND " + available
            ),
            (owner, now, row["id"], now, now - LEASE_SECONDS),
        )
        if cur.rowcount == 1:
            job = dict(row, owner=owner)
            options = json.loads(job["options"] or "{}")
            refresh = options.pop("_refresh", False)
            job["options"] = json.dumps(options)
            rule = report_cache.policy(job["query"], options)
            if rule:
                with report_cache.optional(cur):
                    if not refresh and report_cache.deliver(
                        cur, job["id"], job["user_id"], job["query"], options, rule[0]
                    ):
                        return {} if worker_poll else None
                    if settings.report_cache_coalescing and not refresh:
                        if not report_cache.reserve(cur, rule[0], owner, LEASE_SECONDS):
                            cur.execute(db.sql("""UPDATE research_jobs SET state='queued',owner=NULL,
                                updated=? WHERE id=?"""), (now + 4, job["id"]))
                            return {} if worker_poll else None
                        # Another worker may have published while we waited for the lease.
                        if report_cache.deliver(cur, job["id"], job["user_id"], job["query"], options, rule[0]):
                            cur.execute(db.sql("DELETE FROM report_cache_locks WHERE owner=?"), (owner,))
                            return {} if worker_poll else None
                    job["cache_rule"] = rule
            return job


def save(job, events, state="running", result=None):
    report_id = uuid.uuid4().hex if result is not None else None
    # Embedding is computed before the transaction for the same lock reason
    # as in enqueue(); prepare_embedding returns None when semantic cache is
    # off or the question is personal/time-relative.
    options = json.loads(job.get("options") or "{}")
    vector = (
        semantic_cache.prepare_embedding(job["query"], options) if result is not None else None
    )
    with db.get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            db.sql("""UPDATE research_jobs SET events=?,state=?,updated=?,report_id=?
            WHERE id=? AND owner=? AND state='running'"""),
            (json.dumps(events), state, time.time(), report_id, job["id"], job["owner"]),
        )
        if cur.rowcount != 1:
            return False
        if job.get("cache_rule"):
            with report_cache.optional(cur):
                if state == "running":
                    cur.execute(db.sql("UPDATE report_cache_locks SET deadline=? WHERE owner=?"),
                                (time.time() + LEASE_SECONDS, job["owner"]))
                else:
                    cur.execute(db.sql("DELETE FROM report_cache_locks WHERE owner=?"), (job["owner"],))
            if result is not None and settings.report_cache_enabled:
                with report_cache.optional(cur):
                    report_cache.store(cur, *job["cache_rule"], result, job["created"])
        if result is not None and vector:
            exact_key = (
                job["cache_rule"][0]
                if job.get("cache_rule") and settings.report_cache_enabled
                else None
            )
            with report_cache.optional(cur):
                semantic_cache.store(
                    cur, job["query"], options, result, job["created"], vector,
                    exact_key=exact_key,
                )
        if result is not None:
            metadata = {k: v for k, v in result.items() if k not in ("chart_path", "final_report")}
            db.insert_report(
                cur,
                report_id,
                job["user_id"],
                job["query"],
                result["final_report"],
                result.get("chart_path"),
                metadata,
            )
    return True


def describe(node, output):
    message = MESSAGES[node]
    if node == "researcher":
        metrics = output.get("retrieval_metrics") or {}
        message = (
            f"Accepted {len(output['evidence'])} relevant source passages"
            f" ({metrics.get('rejected_irrelevant', 0)} irrelevant rejected, "
            f"{metrics.get('duplicates_removed', 0)} duplicates removed)"
        )
    if node == "writer" and (audit := (output.get("quality") or {}).get("repair")):
        message = (f"Applied {len(audit['applied'])} of {len(audit['requested'])} requested edits"
                   f" · {len(audit['pending'])} unresolved")
    if node == "writer" and output.get("repair_failed"):
        message = "Kept the original draft because the edits failed validation"
    if node == "critic":
        if output["review_status"] == "repair_failed":
            return {"agent": "validation", "status": "completed",
                    "message": "No edits applied. The original review still stands."}
        if output["review_status"] == "source_matched":
            return {"agent": "validation", "status": "completed",
                    "message": "Matched quoted definitions to sources. AI review skipped."}
        if output["review_status"] == "needs_review":
            message = f"Requested a revision (round {output['revision_count']}) — {output['critic_feedback']}"
        elif output["review_status"] == "verification_incomplete":
            message = "Some claims lack independent confirmation. Review the evidence."
        elif output["review_status"] == "insufficient_evidence":
            message = "Insufficient relevant evidence was retrieved."
        elif not output["approved"]:
            message = "Revision limit reached. The report still needs review."
    if node == "coder" and output.get("chart_path"):
        message = "Rendered a chart from cited values"
    return {"agent": node, "status": "completed", "message": message}


async def process(job):
    events = []
    tracker = usage.Usage(job=job)
    token = usage.current.set(tracker)
    stages = []
    rounds = 0
    options = json.loads(job.get("options") or "{}")
    stream = research_graph.astream({"job_id": job["id"], "query": job["query"], "options": options})
    try:
        while True:
            attempt_start = len(tracker.attempts)
            before = tracker.summary()
            started = time.monotonic()
            step = await asyncio.wait_for(anext(stream), timeout=STEP_TIMEOUT)
            for node, output in step.items():
                seconds = round(time.monotonic() - started, 2)
                event = describe(node, output)
                rounds = output.get("search_rounds", rounds)
                if node == "critic":
                    from app.agents.critic import route_after_critic
                    event["next_agent"] = route_after_critic({**output, "search_rounds": rounds})
                else:
                    event["next_agent"] = {"planner": "researcher", "researcher": "coder",
                                           "coder": "writer", "writer": "critic"}.get(node)
                after = tracker.summary()
                stages.append({
                    "agent": event["agent"], "seconds": seconds,
                    "retries": after["retries"] - before["retries"],
                    "backoff": round(after["backoff"] - before["backoff"], 2),
                    "attempts": tracker.attempts[attempt_start:],
                })
                events.append(dict(event, seconds=seconds))
                if node == "finalize":
                    await asyncio.to_thread(
                        save, job, events, "done", dict(output, usage={**tracker.summary(), "stages": stages})
                    )
                    return
                if not await asyncio.to_thread(save, job, events):
                    return
    except Exception as exc:
        if isinstance(exc, asyncio.TimeoutError):
            error = "A research step timed out. Retry with a narrower question."
        elif isinstance(exc, usage.BudgetReached):
            error = str(exc)
        else:
            error = (
                "Research failed. Check the configured model and search services before retrying."
            )
        log.exception("Job %s failed", job["id"])
        events.append({"agent": "system", "status": "error", "message": error})
        await asyncio.to_thread(save, job, events, "failed")
    finally:
        usage.current.reset(token)
        await stream.aclose()


async def worker():
    while True:
        try:
            job = await asyncio.to_thread(claim, worker_poll=True)
            if job:
                await process(job)
            elif job is None:
                await asyncio.sleep(1.5)
        except Exception as exc:
            log.warning("Queue unavailable (%s)", type(exc).__name__)
            await asyncio.sleep(5)


async def events(job_id, user_id, row):
    delay = 0.5
    previous = []
    heartbeat = time.monotonic()
    owner = None
    while row:
        steps = json.loads(row["events"])
        if owner and row["owner"] != owner:
            previous = []
            yield {"event": "reset", "data": "{}"}
        owner = row["owner"]
        for step in steps[len(previous) :]:
            yield {"event": "agent_step", "data": json.dumps(step)}
        delay = 0.5 if steps != previous else min(3, delay * 1.4)
        previous = steps
        if row["state"] == "done":
            report = await asyncio.to_thread(db.get_report, user_id, row["report_id"])
            if report:
                payload = {
                    "report_id": report["id"],
                    "report": report["report_markdown"],
                    "metadata": report["metadata"],
                    "chart_path": report["chart_path"],
                }
                yield {"event": "final_report", "data": json.dumps(payload)}
            else:
                yield {
                    "event": "failed",
                    "data": json.dumps({"message": "This report was deleted."}),
                }
            return
        if row["state"] in ("cancelled", "failed"):
            message = (steps[-1]["message"] if steps else "Research failed.") if row["state"] == "failed" else "Research stopped."
            yield {"event": "failed", "data": json.dumps({"message": message})}
            return
        if time.monotonic() - heartbeat >= 12:
            yield None
            heartbeat = time.monotonic()
        await asyncio.sleep(delay)
        row = await asyncio.to_thread(read, job_id, user_id)
