from app.agents import planner
from app.tools.evidence import check_draft
from app.tools.paper_search import _deterministic_papers
from app.tools.related import related_papers


def test_sector_scope(monkeypatch):
    query = "agriculture scope in 2026"
    monkeypatch.setattr(planner, "call_llm", lambda *args, **kwargs: "{}")
    tasks = planner.planner_node({"query": query})["subtasks"]
    assert all(any(word in t["description"] for t in tasks) for word in ("career", "industry"))
    papers = [dict(title=title, abstract=f"Research scope in 2026 for {title} and future policy.",
                   url=f"https://example.org/{i}") for i, title in
              enumerate(["ChildSafeAds", "Arabic NLP", "AutoRestTest", "Agriculture technology"])]
    for result in (_deterministic_papers(query, papers, 10), related_papers({"papers": papers, "query": query})):
        assert [p["title"] for p in result] == ["Agriculture technology"]


def test_regional_market_scope():
    evidence = [{"id": "S1", "passage": "India market size was 25 billion dollars in 2024."}]
    claim = "Global market size was 25 billion dollars in 2024 [S1]."
    assert any("geographic scope" in e for e in check_draft(claim, evidence)[1])
    assert not check_draft(claim.replace("Global", "India"), evidence)[1]
