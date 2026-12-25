from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app import rate_limit
from app.config import settings
from app.tools import pdf_parser as pdf
from app.tools import plagiarism_checker as checker
from app.tools.evidence import check_draft
from app.usage import BudgetReached, Usage


def test_contrary_scope_and_duration():
    evidence = [dict(id="S2", passage="Sodium-ion does not undercut LFP at current prices.")]
    assert check_draft("Sodium-ion is cheaper than LFP at current prices [S2].", evidence)[1]
    assert check_draft("Sodium-ion is less expensive than LFP [S2].", evidence)[1]
    assert not check_draft("Sodium-ion does not undercut LFP at current prices [S2].", evidence)[1]
    evidence[0]["passage"] = "Full charge takes 120 minutes. A partial charge takes 20 minutes."
    assert check_draft("Full charge takes 20 minutes [S2].", evidence)[1]
    assert check_draft("Full charge takes 120 minutes [S99].", evidence)[1]


def test_failed_lookup_then_hit(monkeypatch):
    sentence = "The original example in this search has enough words to sample."
    monkeypatch.setattr(settings, "tavily_api_key", "fixture")
    monkeypatch.setattr(checker, "_wikipedia", Mock(side_effect=TimeoutError))
    monkeypatch.setattr(checker, "_tavily", lambda *args: [("https://example.org", sentence)])
    result = checker.check_plagiarism(sentence)
    assert result["originality_score"] is None and result["suspicious_segments"]


def test_shared_sessions(monkeypatch):
    monkeypatch.setattr(settings, "shared_state", True)
    sid = pdf.store_pdf_session("paper.pdf", "content", "owner")
    assert not pdf.get_pdf_session(sid, "other")
    assert pdf.get_pdf_session(sid, "owner")["text"] == "content"
    pdf.delete_pdf_session(sid)
    assert not pdf.get_pdf_session(sid, "owner")
    sid = pdf.store_pdf_session("paper.pdf", "content", "owner")
    monkeypatch.setattr(pdf, "PDF_SESSION_TTL_SECONDS", 0)
    assert not pdf.get_pdf_session(sid, "owner")


def test_shared_limit_and_budget(monkeypatch):
    monkeypatch.setattr(settings, "shared_state", True)
    monkeypatch.setattr(settings, "max_run_usd", 0.03)
    monkeypatch.setattr(settings, "request_ceiling_usd", {"groq": 0.01})
    tracker = Usage()

    def attempt(i):
        try:
            rate_limit.check_rate_limit("scope:user", 5)
        except HTTPException as exc:
            assert exc.status_code == 429
            return "limited"
        try:
            tracker.before_call("groq")
        except BudgetReached:
            return "budget"
        return "ok"

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(attempt, range(12)))
    assert results.count("limited") == 7
    assert results.count("budget") == 2
    assert tracker.summary()["reserved_usd"] == 0.03
    with pytest.raises(BudgetReached, match="No valid"):
        Usage().before_call("unpriced")


def test_wrong_metric_with_right_number():
    evidence = [dict(id="S1", passage="The RED score was 34.5%, BLUE reached 45.2%.")]
    assert check_draft("RED reached 45.2% [S1].", evidence)[1]
    assert not check_draft("BLUE reached 45.2% [S1].", evidence)[1]


def test_budget_stops_network(monkeypatch):
    from app.tools import web_search
    from app.usage import current

    post = Mock()
    monkeypatch.setattr(web_search.httpx, "post", post)
    monkeypatch.setattr(settings, "max_run_usd", 0.01)
    monkeypatch.setattr(settings, "request_ceiling_usd", {"tavily": 0.02})
    token = current.set(Usage())
    try:
        with pytest.raises(BudgetReached):
            web_search.tavily_search("test query", 1)
        post.assert_not_called()
    finally:
        current.reset(token)
