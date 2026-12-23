"""Offline regression tests for the research-quality overhaul."""

from unittest.mock import Mock

from app.agents import critic, planner, writer
from app.tools import llm
from app.tools.evidence import check_draft, collect, numbers, select_evidence
from app.tools.paper_search import filter_relevant_papers


def test_malformed_planner_never_searches_which():
    plan, queries = planner.parse_plan(
        "Which\npollutants\naffect the ozone layer?",
        "How pollution is affecting ozone layer",
        3,
    )
    assert queries[0] == "How pollution is affecting ozone layer"
    assert "Which" not in queries
    assert plan.search_queries == queries


def test_planner_rejects_generic_and_non_string_queries():
    _, queries = planner.parse_plan(
        '["Which", {"query": "pollution ozone"}, null, ""]',
        "How pollution affects ozone",
        3,
    )
    assert queries == ["How pollution affects ozone"]
    _, queries = planner.parse_plan("[]", "NASA ozone research", 3)
    assert queries == ["NASA ozone research"]
    assert planner.validate_query("NASA", "NASA ozone research")
    assert not planner.validate_query("Which", "Which pollutants affect ozone?")


def test_ozone_dictionary_sources_are_rejected():
    records = [
        {
            "title": "Which — Cambridge Dictionary",
            "href": "https://dictionary.example.test/which",
            "body": "Which is used in questions to ask about a choice.",
        },
        {
            "title": "NASA ozone layer recovery",
            "href": "https://nasa.gov/ozone",
            "body": "Pollution from ozone-depleting substances damages stratospheric ozone.",
        },
        {
            "title": "UNEP ozone depletion assessment",
            "href": "https://unep.org/ozone",
            "body": "Chlorofluorocarbons release chlorine that destroys ozone in the stratosphere.",
        },
    ]
    evidence, metrics = select_evidence(
        records,
        "How pollution is affecting ozone layer",
        ["chlorofluorocarbons ozone depletion", "ozone recovery"],
    )
    assert [source["domain"] for source in evidence] == ["nasa.gov", "unep.org"]
    assert metrics["rejected_irrelevant"] == 1


def test_authority_does_not_rescue_irrelevant_source():
    records = [
        {
            "title": "NASA Mars rover",
            "href": "https://nasa.gov/mars",
            "body": "A rover explored a crater on Mars.",
        }
    ]
    evidence, _ = select_evidence(records, "How pollution affects ozone layer")
    assert evidence == []


def test_canonical_and_near_duplicate_deduplication():
    body = "Ozone depletion is caused by chlorine released from chlorofluorocarbons in the stratosphere."
    records = [
        {"title": "Ozone report", "href": "http://www.example.test/ozone/?utm_source=x", "body": body},
        {"title": "Ozone report copy", "href": "https://example.test/ozone", "body": body},
        {"title": "Ozone report syndicated", "href": "https://other.test/ozone", "body": body + " Updated."},
    ]
    evidence, metrics = select_evidence(records, "ozone depletion chlorofluorocarbons")
    assert len(evidence) == 1
    assert metrics["duplicates_removed"] == 2


def test_citation_groups_and_scientific_numbers():
    evidence = collect(
        [
            {
                "title": "Ozone chemistry",
                "href": "https://example.test/ozone",
                "body": "CFC-12 and N2O affect O3. The change was 22 percent on 2027-01-07.",
            },
            {
                "title": "Second source",
                "href": "https://example.test/second",
                "body": "Ozone recovery continues.",
            },
        ]
    )
    draft = "CFC-12 and N₂O affect O₃, with a 22.0% change on 7 January 2027. [S1, S2]"
    _, issues, cited = check_draft(draft, evidence)
    assert issues == []
    assert cited == ["S1", "S2"]
    assert numbers("COVID-19 and CFC-11") == set()
    assert numbers("−5 and 1.2e3") == {"-5", "1200"}


def test_factual_heading_and_unit_change_are_rejected():
    evidence = collect(
        [{"title": "Route", "href": "https://example.test/route", "body": "The route is 5 miles."}]
    )
    _, issues, _ = check_draft("# Ozone fell 99% due to pollution\nThe route is 5 km. [S1]", evidence)
    assert any("Factual heading" in issue for issue in issues)
    assert any("unit" in issue for issue in issues)


def test_critic_approve_with_issues_is_not_approved(monkeypatch):
    evidence = collect(
        [{"title": "Panel efficiency", "href": "https://example.test/panel", "body": "Panel efficiency reached 22%."}]
    )
    monkeypatch.setattr(
        critic,
        "call_llm",
        Mock(
            return_value=(
                '{"verdict":"APPROVE","issues":[{"line":1,"reason":"Fix claim"}],'
                '"missing_research_angles":[],"feedback":"Fix"}'
            )
        ),
    )
    result = critic.critic_node(
        {
            "query": "Compare panel efficiency",
            "draft_report": "Panel efficiency reached 22%. [S1]",
            "evidence": evidence,
            "cited": ["S1"],
            "citation_issues": [],
            "revision_count": 0,
            "options": {"mode": "deep"},
            "coverage": {"overall_coverage": "partial"},
        }
    )
    assert not result["approved"]
    assert result["review_status"] == "needs_review"


def test_repair_applies_valid_subset_and_delete(monkeypatch):
    evidence = collect(
        [{"title": "Panel efficiency", "href": "https://example.test/panel", "body": "Panel efficiency reached 22%."}]
    )
    monkeypatch.setattr(
        writer,
        "call_llm",
        Mock(
            return_value=(
                '{"edits":[{"line":1,"action":"replace",'
                '"text":"Panel efficiency reached 22%. [S1]"},'
                '{"line":2,"action":"delete","text":""},'
                '{"line":3,"action":"replace","text":"Made up 99%. [S1]"}]}'
            )
        ),
    )
    draft, reason = writer.repair(
        {
            "query": "Compare panel efficiency",
            "draft_report": "Wrong.\nUnsupported.\nAlso wrong.",
            "edit_lines": [1, 2, 3],
            "critic_feedback": "Fix claims",
            "citation_issues": [],
        },
        evidence,
    )
    assert reason == ""
    assert draft == "Panel efficiency reached 22%. [S1]\nAlso wrong."  # invalid edit rejected, valid subset applied


def test_writer_fallback_uses_main_gemini_and_gemini_only(monkeypatch):
    monkeypatch.setattr(llm, "_groq_client", None)
    monkeypatch.setattr(llm, "_fallback_ready", lambda: True)
    gemini = Mock(return_value="main model answer")
    monkeypatch.setattr(llm, "_call_gemini_once", gemini)
    assert llm.call_llm("system", "question", task="writer") == "main model answer"
    assert gemini.call_args.args[3] == llm.settings.gemini_model
    assert llm.call_llm("system", "question", task="critic") == "main model answer"
    assert gemini.call_args.args[3] == llm.settings.gemini_model


def test_paper_filter_fails_closed(monkeypatch):
    papers = [
        {
            "title": "Ozone depletion chemistry",
            "abstract": "Chlorine from chlorofluorocarbons destroys stratospheric ozone.",
            "url": "https://example.test/paper",
        },
        {
            "title": "Fisheries report",
            "abstract": "Fish stocks changed in coastal waters.",
            "url": "https://example.test/fish",
        },
    ]
    monkeypatch.setattr(
        "app.tools.llm.call_llm", Mock(side_effect=RuntimeError("provider down"))
    )
    kept = filter_relevant_papers("ozone depletion chlorofluorocarbons", papers)
    assert [paper["title"] for paper in kept] == ["Ozone depletion chemistry"]
