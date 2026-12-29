from unittest.mock import Mock

from app.config import settings
from app.tools.document_evidence import passages
from app.tools.evidence import eligible_for_research
from app.tools.web_search import web_search


def test_second_index(monkeypatch):
    from ddgs.ddgs import DDGS
    monkeypatch.setattr(settings, "tavily_api_key", "")
    search = Mock(side_effect=[[], [dict(title="Library", href="https://example.org", body="Public records")]])
    monkeypatch.setattr(DDGS, "text", search)
    assert web_search("library records")[0]["provider"] == "Yahoo / Brave"
    assert not eligible_for_research(dict(url="https://prezi.com/p/demo"))
    assert not eligible_for_research(dict(url="https://www.quora.com/example"))


def test_late_paragraph():
    html = "<nav>Ignore this</nav>" + "<p>Unrelated material.</p>" * 300
    html += "<p>The satellite recorded seasonal ice retreat over several decades in the Arctic region.</p>"
    html += "<script>satellite ice retreat fake</script>"
    answer = passages(html, "satellite ice retreat", [])
    assert "Arctic" in answer and "fake" not in answer and "Unrelated" not in answer


def test_generic_sector_does_not_replace_subject():
    from app.tools.evidence import topic_match
    query = "IT sector job scope in future"
    assert topic_match(query, "Software employment projections")
    assert not topic_match(query, "Future scope of the textile sector")
    assert not topic_match("Agriculture technology outlook", "Software technology outlook")


def test_page_reused_across_rounds_only_within_a_job(monkeypatch):
    from app import usage
    from app.tools import document_evidence as documents

    fetch = Mock(return_value="<p>The satellite recorded seasonal ice retreat over several decades in the Arctic region.</p>")
    monkeypatch.setattr(documents, "_read", fetch)
    for count in (1, 2):
        token = usage.current.set(usage.Usage())
        try:
            for _ in range(2):
                row = dict(source_type="web", provider="tavily", authority_score=1, relevance_score=1,
                           url="https://example.gov/ice", passage="ice")
                documents.enrich([row], "satellite ice retreat", [])
                assert row["passage_origin"] == "html"
                assert fetch.call_count == count
        finally:
            usage.current.reset(token)


def test_enrichment_before_limit_and_no_change_on_empty():
    from app.tools.evidence import select_evidence

    rows = [dict(title="Regional polar research", url="https://a.gov/ice",
                 body="Satellite ice retreat patterns were recorded by field staff."),
            dict(title="Satellite records", url="https://b.gov/ice",
                 body="Ice measurements during an expedition in the north.")]
    query = "satellite ice retreat patterns Arctic"
    baseline = select_evidence(rows, query, limit=1)
    assert baseline[0][0]["domain"] == "a.gov"
    assert select_evidence(rows, query, limit=1, enrich_pages=lambda *args: None) == baseline

    def enrich(records, *args):
        next(r for r in records if r["domain"] == "b.gov")["passage"] = (
            "Satellite ice retreat patterns Arctic observations span four decades of seasonal changes."
        )

    result, _ = select_evidence(rows, query, limit=1, enrich_pages=enrich)
    assert result[0]["domain"] == "b.gov"
    assert result[0]["relevance_score"] > baseline[0][0]["relevance_score"]


def test_enrich_top_four_by_priority(monkeypatch):
    from app.tools import document_evidence as documents

    fetch = Mock(return_value="")
    monkeypatch.setattr(documents, "_read", fetch)
    rows = [dict(source_type="web", provider="tavily", authority_score=1, relevance_score=i / 10,
                 url=f"https://example.gov/{i}", passage="ice") for i in range(5)]
    documents.enrich(rows, "ice", [])
    assert {c.args[0] for c in fetch.call_args_list} == {r["url"] for r in rows[1:]}
