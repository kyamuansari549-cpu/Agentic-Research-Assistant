import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app import db, jobs, usage
from app.agents import critic, researcher, writer
from app.config import settings
from app.graph import research_graph
from app.main import app
from app.tools import llm
from app.tools.evidence import check_draft, collect


def run():
    return research_graph.invoke({"job_id": "test", "query": "Compare panel efficiency"})


def test_claim_checked_and_linked(providers):
    report = run()
    assert report["review_status"] == "approved"
    assert "[S1](https://example.test/study)" in report["final_report"]
    assert providers[0]["body"] in critic.call_llm.call_args.args[1]


@pytest.mark.parametrize(
    "draft",
    [
        "Uncited assertion.",
        "Wrong source [S3]",
        "Unsupported 95% [S1]",
        "[Invented](https://unrelated.test) [S1]",
        "",
        "## Headings only",
    ],
)
def test_invalid_claims_need_review(providers, draft):
    clean, issues, _ = check_draft(draft, collect(providers))
    assert issues
    assert "unrelated.test" not in clean


def test_no_sources_no_approval(providers):
    researcher._throttled_search.return_value = []
    report = run()
    assert report["review_status"] == "insufficient_evidence"
    assert not report["approved"]
    writer.call_llm.assert_not_called()


def test_revision_can_fix_invalid_source(providers):
    writer.call_llm.side_effect = ["A bad reference [S4]", '{"1":"The panels reached 22% [S1]"}']
    report = run()
    assert report["approved"] and report["revision_count"] == 1
    assert researcher._throttled_search.call_count == 3  # anchor, angle, coverage recovery
    assert "Unknown source" in writer.call_llm.call_args.args[1]
    assert researcher._fetch_and_filter_papers.call_count == 1


def test_full_job_persists_feedback_and_replays_without_new_calls(providers, user):
    u, headers = user
    critic.call_llm.return_value = "VERDICT: REVISE\nFEEDBACK: Missing comparison."
    writer.call_llm.side_effect = [
        "Missing [example](https://invented.test/paper) [S2]",
        '{"1":"The panels reached 22% [S1]"}',
    ]
    with TestClient(app) as api:
        job = api.post("/api/research", json={"query": "Compare"}, headers=headers).json()["job_id"]
        endpoint = f"/api/research/{job}/stream"
        assert api.get(endpoint).status_code == 401
        for _ in range(60):
            if jobs.read(job, u["id"])["state"] in ("done", "failed"):
                break
            time.sleep(0.1)
        assert jobs.read(job, u["id"])["state"] == "done"
        first = api.get(endpoint, headers=headers)
        assert "event: final_report" in first.text
        assert api.get(endpoint, headers=headers).text == first.text
        assert critic.call_llm.call_count == 2
        rows = api.get("/api/reports", headers=headers).json()
        assert len(rows) == 1
        report = api.get("/api/reports/" + rows[0]["id"], headers=headers).json()
        stages = report["metadata"]["usage"]["stages"]
        assert [s["agent"] for s in stages].count("writer") == 2
        assert all(s["seconds"] >= 0 for s in stages)
        assert report["metadata"]["review_status"] == "revision_limit_reached"
        assert "Missing comparison" in report["metadata"]["critic_feedback"]
        assert "invented.test" not in report["report_markdown"]


def test_cancel_and_job_ownership(user):
    u, _ = user
    jid = jobs.enqueue(u["id"], "Question")
    assert not jobs.read(jid, "other")
    assert not jobs.cancel(jid, "other")
    task = jobs.claim()
    assert jobs.claim() is None
    assert jobs.cancel(jid, u["id"])
    assert not jobs.save(task, [], "done", {"final_report": "late"})
    assert db.list_reports(u["id"]) == []


def test_stale_lease_recovery(user, monkeypatch):
    u, _ = user
    jid = jobs.enqueue(u["id"], "Question")
    stale = jobs.claim()
    monkeypatch.setattr(jobs, "LEASE_SECONDS", -1)
    replacement = jobs.claim()
    assert replacement["id"] == jid and replacement["owner"] != stale["owner"]
    assert not jobs.save(stale, [])
    assert jobs.save(replacement, [])


def test_terminal_provider_error(providers, user):
    u, _ = user
    writer.call_llm.side_effect = RuntimeError("private provider detail")
    jid = jobs.enqueue(u["id"], "Compare panel efficiency")
    asyncio.run(jobs.process(jobs.claim()))
    row = jobs.read(jid, u["id"])
    assert row["state"] == "failed"
    assert "private provider" not in row["events"]
    assert db.list_reports(u["id"]) == []


def test_model_fallback_and_tracker(monkeypatch):
    from unittest.mock import Mock

    monkeypatch.setattr(settings, "google_api_key", "fixture")
    monkeypatch.setattr(settings, "llm_fallback_enabled", True)
    monkeypatch.setattr(llm, "_groq_client", object())
    monkeypatch.setattr(
        llm, "_call_groq_once", Mock(side_effect=llm._TransientLLMError("groq", 429))
    )
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    response = Mock(status_code=200)
    response.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": "answer"}]}}],
        "usageMetadata": {"promptTokenCount": 40, "totalTokenCount": 60},
    }
    monkeypatch.setattr(llm.httpx, "post", Mock(return_value=response))
    monkeypatch.setattr(settings, "gemini_input_per_million", 1.0)
    monkeypatch.setattr(settings, "gemini_output_per_million", 2.0)
    token = usage.current.set(usage.Usage())
    try:
        assert llm.call_llm("system", "input") == "answer"
        stats = usage.current.get().summary()
        assert stats["retries"] == 1 and stats["backoff"] == 0
        assert stats["tokens"] == 60 and stats["estimated_usd"] == 0.00008
        usage.current.get().record("groq", settings.max_job_tokens, 0)
        with pytest.raises(usage.BudgetReached):
            llm.call_llm("system", "input")
    finally:
        usage.current.reset(token)


def test_old_reports_upgrade(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "_DB_PATH", str(tmp_path / "legacy.db"))
    with db.get_conn() as conn:
        conn.execute(
            "CREATE TABLE reports (id TEXT, user_id TEXT, created_at REAL, report_markdown TEXT)"
        )
        conn.execute("INSERT INTO reports VALUES ('r','u',0,'Earlier report')")
    db.init_db()
    db.init_db()
    assert db.get_report("u", "r")["metadata"] == {}
    assert db.get_report("u", "r")["report_markdown"] == "Earlier report"


def test_quick_web_research(providers):
    critic.call_llm.return_value = "VERDICT: REVISE\nFEEDBACK: More data needed"
    options = {"mode": "quick", "scope": "web", "format": "brief"}
    research_graph.invoke({"job_id": "test", "query": "Compare panels", "options": options})
    researcher._fetch_and_filter_papers.assert_not_called()
    writer.call_llm.assert_called_once()
    assert "executive summary" in writer.call_llm.call_args.args[0]


def test_academic_papers_only(providers):
    researcher._fetch_and_filter_papers.return_value = providers
    options = {"mode": "academic", "scope": "papers", "format": "comparison"}
    research_graph.invoke({"job_id": "test", "query": "Compare panels", "options": options})
    researcher._throttled_search.assert_not_called()
    assert "study methods" in writer.call_llm.call_args.args[0]


def test_deep_revision_reuses_passages_and_chart(providers):
    from app.agents import coder, planner

    planner.call_llm.return_value = '["panel efficiency measurements", "solar panel comparison", "panel light conversion"]'
    writer.call_llm.side_effect = [
        "First panel reached 18% [S1]\nSecond was higher [S1]",
        '{"2":"Second panel reached 22% [S1]"}',
    ]
    critic.call_llm.side_effect = [
        "VERDICT: REVISE\nLINES: 2\nFEEDBACK: Clarify the comparison.",
        "VERDICT: APPROVE\nFEEDBACK: None",
    ]
    report = run()
    assert report["approved"]
    assert researcher._throttled_search.call_count == 5  # anchor + 3 angles + recovery
    coder.call_llm.assert_called_once()
    assert writer.call_llm.call_count == critic.call_llm.call_count == 2
    assert report["draft_report"] == "First panel reached 18% [S1]\nSecond panel reached 22% [S1]"
    assert "Clarify the comparison" in writer.call_llm.call_args.args[1]


def test_reviewer_gets_cited_and_uncited_passages(providers):
    providers.append(dict(title="Panel efficiency replication", href="https://example.test/b", body="Panel efficiency replication data."))
    run()
    assert "Panel efficiency replication data." in writer.call_llm.call_args.args[1]
    # Critic now also sees uncited evidence to catch omitted angles/conflicts.
    assert "Panel efficiency replication data." in critic.call_llm.call_args.args[1]
    assert providers[0]["body"] in critic.call_llm.call_args.args[1]


def test_missing_evidence_adds_one_search_without_replacing_sources(providers):
    writer.call_llm.side_effect = ["Original [S1]", '{"0":"Replication data. [S2]"}']
    extra = dict(title="Panel efficiency replication", href="https://example.test/new", body="Replication panel efficiency data.")
    # Initial anchor + planner query, then critic-triggered targeted search.
    researcher._throttled_search.side_effect = [providers, providers, providers, [extra]]
    critic.call_llm.side_effect = [
        "VERDICT: SEARCH\nLINES: 0\nFEEDBACK: Check replication.",
        "VERDICT: APPROVE\nFEEDBACK: None",
    ]
    report = run()
    assert researcher._throttled_search.call_count == 4
    assert researcher._throttled_search.call_args.args[0] == "Compare panel efficiency"
    assert [s["url"] for s in report["evidence"]] == [providers[0]["href"], extra["href"]]
    assert report["draft_report"] == "Original [S1]\nReplication data. [S2]"
    assert "[S2] Panel efficiency replication" in writer.call_llm.call_args.args[1]


@pytest.mark.parametrize(
    "mode,topic,paraphrase,skip",
    [
        ("deep", "rain", False, True),
        ("quick", "rain", False, True),
        ("academic", "rain", False, False),
        ("deep", "rain", True, False),
        ("quick", "medicine", False, False),
        ("deep", "investment", False, False),
        ("deep", "law", False, False),
    ],
)
def test_definition_review_routing(providers, mode, topic, paraphrase, skip):
    from app.agents import planner

    planner.call_llm.return_value = '{"low_risk_definition":true,"queries":["definition"]}'
    first = f"{topic} is a familiar term."
    second = f"{topic} is a common word."
    providers[0]["body"] = first
    providers.append(dict(title="Definition", href="https://other.test/a", body=second))
    if paraphrase:
        second = "rain refers to precipitation."
    writer.call_llm.return_value = f"{first} [S1]\n{second} [S2]"
    report = research_graph.invoke(
        {"job_id": "test", "query": f"What is {topic}?", "options": {"mode": mode}}
    )
    assert (report["review_status"] == "source_matched") is skip
    assert critic.call_llm.call_count == int(not skip)
    assert report["approved"] is not skip


@pytest.mark.parametrize(
    "edits",
    [
        '{"1":"Unrequested modification [S1]"}',
        '{"2":"Made up 99% [S1]"}',
        '{"2":"Unregistered source [S22]"}',
        "Not JSON",
    ],
)
def test_invalid_edits_preserve_original_review(providers, edits):
    original = "First panel reached 18% [S1]\nSecond was higher [S1]"
    writer.call_llm.side_effect = [original, edits, edits]  # one bounded correction retry
    critic.call_llm.return_value = "VERDICT: REVISE\nLINES: 2\nFEEDBACK: Give exact figures."
    report = run()
    assert report["review_status"] == "repair_failed"
    assert not report["approved"]
    assert report["draft_report"] == original
    assert "Give exact figures" in report["critic_feedback"]
    critic.call_llm.assert_called_once()


def test_ozone_explanation_does_not_request_chart(providers):
    from app.agents import coder

    report = research_graph.invoke({"job_id": "test", "query": "How does pollution affect ozone?"})
    assert report["chart_path"] is None
    coder.call_llm.assert_not_called()


def test_targeted_edit_keeps_cited_passage_and_omits_other_lines(providers):
    providers.extend(
        {
            "title": f"Panel efficiency study {i}",
            "href": f"https://example.test/{i}",
            "body": (
                f"Panel efficiency observation {i} used method {i} in region {i} "
                f"with material {i} and measured conversion under condition {i}."
            ),
        }
        for i in range(2, 10)
    )
    writer.call_llm.side_effect = [
        "Panel efficiency observation 2 used method 2. [S1]\nLast observation [S8]",
        '{"edits":{"2":"Panel efficiency observation 9 used method 9. [S8]"}}',
    ]
    critic.call_llm.side_effect = [
        "VERDICT: REVISE\nLINES: 2\nFEEDBACK: Clarify.",
        "VERDICT: APPROVE\nLINES: None\nFEEDBACK: None",
    ]
    report = run()
    repair_prompt = writer.call_llm.call_args.args[1]
    assert "Last observation" in repair_prompt
    assert "Panel efficiency observation 9" in repair_prompt
    assert report["draft_report"] == "Panel efficiency observation 2 used method 2. [S1]\nPanel efficiency observation 9 used method 9. [S8]"
    assert report["approved"]
