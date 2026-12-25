import pytest

from app import db, jobs, usage
from app.tools import follow_up


def test_recovered_spending_and_cancel(user, monkeypatch):
    monkeypatch.setattr(usage.settings, "max_run_usd", 1)
    monkeypatch.setattr(usage.settings, "request_ceiling_usd", {"groq": 0.75})
    uid = user[0]["id"]
    jid = jobs.enqueue(uid, "Test")
    first = jobs.claim()
    usage.Usage(job=first).before_call("groq")
    with db.get_conn() as conn:
        conn.execute("UPDATE research_jobs SET updated=0")
    second = jobs.claim()
    with pytest.raises(usage.BudgetReached, match="spend"):
        usage.Usage(job=second).before_call("groq")
    jobs.cancel(jid, uid)
    with pytest.raises(usage.BudgetReached, match="stopped"):
        usage.Usage(job=second).before_call("groq")


def test_history_cursor_and_filter():
    with db.get_conn() as conn:
        for i in range(55):
            db.insert_report(conn.cursor(), str(i), "u", f"{i}% data", "", None, {})
        conn.execute("UPDATE reports SET created_at=1")
    page = db.list_reports("u")
    assert len(page) == 50
    assert len(db.list_reports("u", "1:" + page[-1]["id"])) == 5
    assert len(db.list_reports("u", search="54%")) == 1
    assert not db.list_reports("other")


def test_follow_up(monkeypatch):
    report = "a " * 12000 + "unique finding" + " b" * 10000
    sources = [
        dict(id="S1", passage="The measured efficiency reached 22%.", url="https://example.org")
    ]
    assert "unique finding" in follow_up.context(report, "unique finding", sources)[0]
    for answer in [
        "Efficiency reached 42% [S1].",
        "Efficiency reached 22% [S9].",
        "Efficiency reached 22%.",
    ]:
        monkeypatch.setattr(follow_up, "call_llm", lambda *a, **kw: answer)
        assert (
            follow_up.answer_follow_up(report, "Efficiency?", [], sources) == follow_up.UNSUPPORTED
        )


def test_semantic_review(monkeypatch):
    from app.tools import verification

    evidence = [dict(id="S1", passage="The two panels produced more power.")]
    for raw, expected in [
        ('{"C1/S1":{"supported":true,"quote":"The two panels produced more power."}}', True),
        ('{"C1/S1":{"supported":true,"quote":"The two panels produced less power."}}', False),
        ('{"C1/S1":{"supported":false}}', False),
        ("{}", False),
        ("invalid", False),
    ]:
        monkeypatch.setattr(verification, "call_llm", lambda *a, **kw: raw)
        assert (
            verification.verify_answer("Two panels produced more power [S1].", evidence) is expected
        )


def test_compare_ownership(user):
    from fastapi import HTTPException

    from app.reports import report_follow_up
    from app.schemas import FollowUpRequest

    with db.get_conn() as conn:
        db.insert_report(conn.cursor(), "a", user[0]["id"], "question", "answer", None, {})
        db.insert_report(conn.cursor(), "b", "other", "question", "answer", None, {})
    with pytest.raises(HTTPException) as error:
        report_follow_up("a", FollowUpRequest(question="compare", compare_id="b"), user[0])
    assert error.value.status_code == 404


def test_library(user):
    from app.reports import organise_report
    from app.schemas import LibraryEntry

    uid = user[0]["id"]
    with db.get_conn() as conn:
        db.insert_report(conn.cursor(), "a", uid, "question", "answer", None, {})
    organise_report("a", LibraryEntry(title="Draft", folder="Solar", starred=True), user[0])
    assert db.list_reports(uid, search="solar", starred=True)[0]["query"] == "question"
    assert not db.list_reports("other", starred=True)


def test_dashboard():
    from evaluation.dashboard import dashboard

    result = dashboard(
        [dict(provider="<demo>", task="critic", seconds=2, correct=False, answer="private")]
    )
    assert "&lt;demo&gt;" in result and "0/1" in result and "private" not in result
    assert "Mock benchmark" in dashboard({"rows": []})


def test_field_study():
    from evaluation.field_study import bank, score

    assert len({q["question"] for q in bank()}) == 100
    record = dict(
        id="T01Q1",
        completed=True,
        approved=True,
        material_error=None,
        supported=3,
        unsupported=1,
        uncertain=1,
        seconds=10,
        usd=None,
    )
    result = score([record])
    assert result["support_rate"] == 0.75
    assert result["incorrect_approval_rate"] is None and result["mean_usd"] is None
    with pytest.raises(ValueError):
        score([record, record])


def test_second_report_reassigns_source_ids(user, monkeypatch):
    from app import reports
    from app.schemas import FollowUpRequest

    with db.get_conn() as conn:
        for key in ("first", "second"):
            evidence = [{"id": "S1", "title": key, "passage": key, "url": f"https://{key}.example"}]
            db.insert_report(
                conn.cursor(), key, user[0]["id"], "q", "a", None, {"evidence": evidence}
            )

    def compare(report, question, history, evidence):
        assert [(s["id"], s["passage"]) for s in evidence] == [("S1", "first"), ("S2", "second")]
        return "ok"

    monkeypatch.setattr(reports, "answer_follow_up", compare)
    req = FollowUpRequest(question="Compare", compare_id="second")
    assert reports.report_follow_up("first", req, user[0]).answer == "ok"
