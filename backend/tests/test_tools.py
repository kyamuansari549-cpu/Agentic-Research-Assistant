from unittest.mock import Mock

from app.config import settings
from app.tools import gap_finder, paper_search
from app.tools import plagiarism_checker as checker
from app.tools.ai_detector import detect_ai_content
from app.tools.document_search import select_passages

SAMPLE = "This sample has enough characters to be matched with a search engine result."


def test_all_searches_failed(monkeypatch):
    monkeypatch.setattr(settings, "tavily_api_key", "fixture")
    monkeypatch.setattr(checker.httpx, "get", Mock(side_effect=TimeoutError))
    monkeypatch.setattr(checker.httpx, "post", Mock(side_effect=TimeoutError))
    result = checker.check_plagiarism(SAMPLE)
    assert result["sentences_checked"] == 0
    assert result["originality_score"] is None and result["risk_level"] == "Unknown"
    assert "unavailable" in result["overall_summary"]


def test_partial_results_keep_links_without_score(monkeypatch):
    monkeypatch.setattr(settings, "tavily_api_key", "fixture")
    monkeypatch.setattr(checker, "_wikipedia", lambda s: [("https://example.test/source", SAMPLE)])
    monkeypatch.setattr(checker, "_tavily", Mock(side_effect=TimeoutError))
    result = checker.check_plagiarism(
        SAMPLE + " Another sentence describing the dataset in much greater detail."
    )
    assert result["sentences_checked"] == 1 and result["sentences_sampled"] == 2
    assert len(result["suspicious_segments"]) == 1
    assert result["originality_score"] is None


def test_successful_empty_results(monkeypatch):
    monkeypatch.setattr(settings, "tavily_api_key", "fixture")
    monkeypatch.setattr(checker, "_wikipedia", lambda s: [])
    monkeypatch.setattr(checker, "_tavily", lambda *args: [])
    assert checker.check_plagiarism(SAMPLE)["originality_score"] == 100


def test_pdf_uses_last_page_and_middle(monkeypatch):
    document = (
        "\n".join(
            f"--- Page {n} ---\n" + "words " * 410 + ("spectrometer" if n == 6 else "")
            for n in range(1, 13)
        )
        + " FinalMarker"
    )
    context, pages, partial = select_passages(document, "What spectrometer was used?")
    assert partial and len(context) <= 12000
    assert "spectrometer" in context and 6 in pages
    call = Mock(return_value="FinalMarker [p. 12]")
    monkeypatch.setattr(gap_finder, "call_llm", call)
    reply = gap_finder.chat_with_pdf(document, "What appears on the last page?")
    assert "FinalMarker" in call.call_args.args[1] and 12 in reply["pages"]


def test_cache_supports_unicode_and_distinct_topics(monkeypatch):
    monkeypatch.setattr(paper_search, "_paper_cache", {})
    first, second = "सौर ऊर्जा", "समुद्री जीवन"
    paper_search._cache_put(first, 3, [{"title": "solar"}])
    assert paper_search._cache_get(first, 3)
    assert paper_search._cache_get(second, 3) is None
    assert paper_search._norm_title("C++") != paper_search._norm_title("C")
    paper_search._cache_put(" ", 3, [{"title": "blank"}])
    assert paper_search._cache_get("", 3) is None


def test_writing_style_avoids_authorship_claims():
    analysis = detect_ai_content(SAMPLE * 12)
    assert "ai_probability" not in analysis and "verdict" not in analysis
    assert "style_score" in analysis


def test_web_fallback_without_real_network(monkeypatch):
    import httpx

    from app.tools import web_search

    monkeypatch.setattr(settings, "tavily_api_key", "fixture")
    monkeypatch.setattr(web_search.httpx, "post", Mock(side_effect=httpx.ReadTimeout("timeout")))
    sample = {"title": "Example", "href": "https://example.test/", "body": "Source passage"}
    from ddgs.ddgs import DDGS as SearchClient

    search = Mock(return_value=[sample])
    monkeypatch.setattr(SearchClient, "text", search)
    result = web_search.web_search("example")
    assert result[0]["href"] == sample["href"]
    assert result[0]["provider"] == "duckduckgo"
    assert result[0]["query"] == "example"
    assert search.call_args.kwargs["backend"] == "duckduckgo"


def test_tavily_results_are_normalized(monkeypatch):
    from app.tools import web_search

    monkeypatch.setattr(settings, "tavily_api_key", "fixture")
    response = Mock()
    response.json.return_value = {
        "results": [{"url": "https://example.test", "content": "Passage"}]
    }
    post = Mock(return_value=response)
    monkeypatch.setattr(web_search.httpx, "post", post)
    result = web_search.web_search("example")
    assert result[0]["body"] == "Passage"
    assert post.call_args.kwargs["timeout"] == 15
