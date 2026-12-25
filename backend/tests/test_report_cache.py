import asyncio
import json

import pytest

from app import db, jobs
from app import report_cache as cache
from app.config import settings

QUERY = "How are sodium-ion batteries changing electric vehicles?"
OPT = dict(mode="deep", scope="all", format="report")


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "report_cache_enabled", True)
    monkeypatch.setattr(settings, "report_cache_coalescing", True)


def approved():
    source = dict(
        id="S1",
        title="Study",
        passage="The trial used cells.",
        url="https://example.org/trial",
        private="secret",
    )
    ref = dict(id="S1", excerpt=source["passage"], scope=[])
    binding = dict(claim_id="C1", text=source["passage"], line=1, conflicts=[], sources=[ref])
    quality = dict(
        claim_bindings=[binding],
        claims=1,
        cited_sources=1,
        strong_source_count=1,
        citation_issues=0,
        independent_checks=[],
        draft_flags=[],
        repair={},
    )
    return dict(
        approved=True,
        review_status="approved",
        quality=quality,
        evidence=[source],
        final_report="The trial used cells [S1](https://example.org/trial).",
        cited=["S1"],
        revision_count=0,
        options=OPT,
        coverage={"overall_coverage": "sufficient"},
        notes=[{"note": "secret"}],
        usage={"calls": 7},
        plan="secret",
    )


def seed():
    jid = jobs.enqueue("one", QUERY, OPT)
    job = jobs.claim()
    assert jobs.save(job, [], "done", approved())
    return jobs.read(jid, "one")["report_id"]


def test_delivery_and_isolation():
    first = seed()
    second = jobs.enqueue("two", QUERY[:-1], OPT)
    row = jobs.read(second, "two")
    assert row["state"] == "done" and not jobs.claim()
    assert first != row["report_id"] and db.get_report("two", first) is None
    assert db.delete_report("one", first)
    report = db.get_report("two", row["report_id"])
    assert "secret" not in json.dumps(report)
    assert report["metadata"]["usage"]["calls"] == 0

    async def read():
        return [e async for e in jobs.events(second, "two", row)]

    assert asyncio.run(read())[-1]["event"] == "final_report"
    assert jobs.read(second, "one") is None


@pytest.mark.parametrize("change", [dict(mode="quick"), dict(scope="papers"), dict(format="brief")])
def test_options(change):
    assert cache.policy(QUERY, OPT) != cache.policy(QUERY, OPT | change)


@pytest.mark.parametrize(
    "query", ["My private survey", "Latest AI news", QUERY + " for me", "test@site.org"]
)
def test_private(query):
    assert not cache.policy(query, OPT)


@pytest.mark.parametrize(
    "a,b",
    [("C++", "C"), ("C#", "C"), ("2.5%", "25%"), ("US", "us"), ("-10", "10"), ("2026", "2025")],
)
def test_normalization(a, b):
    assert cache.normalize(a) != cache.normalize(b)


@pytest.mark.parametrize(
    "status",
    [
        "needs_review",
        "verification_incomplete",
        "repair_failed",
        "source_matched",
        "revision_limit_reached",
        "citation_validation_failed",
        "insufficient_evidence",
    ],
)
def test_rejected(status):
    assert cache.snapshot(approved() | dict(review_status=status)) is None


@pytest.mark.parametrize(
    "change",
    [
        dict(repair=dict(pending=[1])),
        dict(citation_issues=1),
        dict(independent_checks=[dict(verdict="unclear")]),
        dict(draft_flags=["bad"]),
    ],
)
def test_quality(change):
    result = approved()
    result["quality"].update(change)
    assert cache.snapshot(result) is None


def test_refresh_and_invalidation():
    seed()
    jobs.enqueue("two", QUERY, OPT, force_refresh=True)
    fresh = jobs.claim()
    assert json.loads(fresh["options"]) == OPT
    jobs.save(fresh, [], "failed")
    assert jobs.read(jobs.enqueue("three", QUERY, OPT), "three")["state"] == "done"
    cache.invalidate(cache.policy(QUERY, OPT)[0])
    assert jobs.read(jobs.enqueue("four", QUERY, OPT), "four")["state"] == "queued"


def test_version_expiry(monkeypatch):
    seed()
    monkeypatch.setattr(settings, "report_cache_version", "v2")
    assert jobs.read(jobs.enqueue("two", QUERY, OPT), "two")["state"] == "queued"
    monkeypatch.setattr(settings, "report_cache_version", "v1")
    with db.get_conn() as conn:
        conn.cursor().execute("UPDATE report_cache SET expires=0")
    assert jobs.read(jobs.enqueue("three", QUERY, OPT), "three")["state"] == "queued"


def test_coalescing():
    ids = [jobs.enqueue(str(i), QUERY, OPT) for i in range(20)]
    first = jobs.claim()
    assert not jobs.claim()
    assert jobs.cancel(ids[2], "2")
    assert jobs.save(first, [], "done", approved())
    with db.get_conn() as conn:
        conn.cursor().execute("UPDATE research_jobs SET updated=0 WHERE state='queued'")
    for _ in ids:
        assert not jobs.claim()
    assert len({jobs.read(j, str(i))["report_id"] for i, j in enumerate(ids) if i != 2}) == 19


def test_cache_failure():
    with db.get_conn() as conn:
        conn.cursor().execute("DROP TABLE report_cache")
    assert db.get_report("one", seed())["report_markdown"]


def test_parallel_claim_and_cancel():
    from concurrent.futures import ThreadPoolExecutor

    for i in range(8):
        jobs.enqueue(str(i), QUERY, OPT)
    with ThreadPoolExecutor(8) as pool:
        owners = [job for job in pool.map(lambda _: jobs.claim(), range(8)) if job]
    assert len(owners) == 1
    assert jobs.cancel(owners[0]["id"], owners[0]["user_id"])
    with db.get_conn() as conn:
        conn.cursor().execute("UPDATE research_jobs SET updated=0 WHERE state='queued'")
    assert jobs.claim()


def test_refresh_replaces_only_approved():
    seed()
    for status in ["needs_review", "approved"]:
        jobs.enqueue("two", QUERY, OPT, force_refresh=True)
        result = approved() | dict(
            review_status=status, final_report="Updated study [S1](https://example.org/trial)."
        )
        assert jobs.save(jobs.claim(), [], "done", result)
        row = jobs.read(jobs.enqueue("three", QUERY, OPT), "three")
        report = db.get_report("three", row["report_id"])
        assert ("Updated" in report["report_markdown"]) == (status == "approved")


def test_cache_off(monkeypatch):
    seed()
    monkeypatch.setattr(settings, "report_cache_enabled", False)
    assert jobs.read(jobs.enqueue("two", QUERY, OPT), "two")["state"] == "queued"


def test_warm_delivery():
    from statistics import median
    from time import perf_counter

    seed()
    times = []
    for i in range(100):
        start = perf_counter()
        user = f"reader-{i}"
        row = jobs.read(jobs.enqueue(user, QUERY, OPT), user)
        assert db.get_report(user, row["report_id"])["metadata"]["delivery_type"] == "cached"
        times.append((perf_counter() - start) * 1000)
    print(
        f"SQLite enqueue + read + load (100 hits) median {median(times):.2f} ms, p95 {sorted(times)[94]:.2f} ms"
    )


def test_relevant_papers_and_cache():
    from app.tools.related import related_papers

    paper = dict(title="Sodium-ion batteries in electric vehicles", authors=["Researcher"],
                 year=2024, citations=13, url="http://arxiv.org/abs/1706.03762",
                 abstract="We evaluate sodium-ion batteries in electric vehicles under different charging conditions.")
    state = dict(query=QUERY, papers=[paper, paper], options=OPT)
    papers = related_papers(state)
    assert len(papers) == 1 and papers[0]["citations"] == 13
    assert papers[0]["pdf_url"] == "https://arxiv.org/pdf/1706.03762"
    assert not related_papers(dict(state, options={"scope":"web"}))
    result = approved()
    result["related_papers"] = papers
    result["evidence"][0]["pdf_url"] = papers[0]["pdf_url"]
    cached = json.loads(cache.snapshot(result))
    assert cached["related_papers"] == papers
    assert cached["evidence"][0]["pdf_url"] == papers[0]["pdf_url"]


@pytest.mark.parametrize("url", [None, "javascript:alert(1)", "https://localhost/file.pdf",
                                  "https://example.org/doc?token=secret"])
def test_publisher_only(url):
    from app.tools.related import public_papers

    papers = public_papers([dict(url="https://example.org/article", title="Study", pdf_url=url)])
    assert papers[0]["pdf_url"] == ""
