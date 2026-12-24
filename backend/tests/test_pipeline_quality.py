"""Network-free checks of production paths with controlled evidence."""
import json
from threading import Barrier
from unittest.mock import Mock

import pytest

from app.agents import coder, critic, writer
from app.tools import corroboration, evidence, llm
from evaluation.benchmark import load_topics


@pytest.mark.parametrize("topic", load_topics(), ids=lambda topic: topic["id"])
def test_topic_evidence_pipeline(topic, monkeypatch):
    query = topic["question"]
    angle = topic["expected_angles"][0]
    passage = f"{query}. This study examines {angle} using a sample of 120 records."
    records = [
        dict(title=query, body=passage, url="https://mirror.example.org/copy"),
        dict(title=query, abstract=passage, doi="10.1234/example", url="https://campus.edu/paper"),
        dict(title="Unrelated", body="Grammar exercises about pronouns.", url="https://example.gov/abc"),
    ]
    sources, _ = evidence.select_evidence(records, query, [angle])
    assert [s["url"] for s in sources] == ["https://campus.edu/paper"]
    state = dict(query=query, research_angles=[angle], evidence=sources, options={"mode": "deep"})
    draft = f"The study examines {angle} using a sample of 120 records [S1]."
    model = Mock(return_value=draft)
    monkeypatch.setattr(writer, "call_llm", model)
    result = writer.writer_node(state)
    assert result["cited"] == ["S1"] and not result["citation_issues"]
    assert passage in model.call_args.args[1]
    assert evidence.check_draft(draft.replace("120 records", "9999 records"), sources)[1]
    assert evidence.check_draft(draft.replace("S1", "S99"), sources)[1]
    assert evidence.check_draft(draft + "\n" + draft, sources)[1]


def test_clean_markup():
    raw = "### <u>Ozone</u> &amp; O<sub>3</sub> <script>bad()</script> 2 < 5"
    assert evidence.clean_passage(raw) == "Ozone & O3 2 < 5"
    assert not evidence.eligible_for_research({"url": "https://example.org/advertorial/story"})


def test_parallel_review_cache_and_invalidation(monkeypatch):
    barrier = Barrier(2, timeout=4)
    def verify(state):
        barrier.wait()
        return []
    def review(*args, **kwargs):
        barrier.wait()
        return json.dumps({"verdict": "APPROVE", "issues": []})
    model = Mock(side_effect=review)
    monkeypatch.setattr(critic, "call_llm", model)
    monkeypatch.setattr(critic, "crosscheck", verify)
    state = dict(query="solar power", evidence=[dict(id="S1", passage="Solar power.")],
                 draft_report="Solar power [S1].", cited=["S1"], verify_enabled=True)
    first = critic.critic_node(state)
    assert first["approved"]
    state.update(first, verification_queries=["solar"])
    check = Mock(return_value=[])
    monkeypatch.setattr(critic, "crosscheck", check)
    assert critic.critic_node(state)["approved"]
    check.assert_called_once()
    model.assert_called_once()
    state["evidence"][0]["passage"] = "Changed."
    model.side_effect = None
    model.return_value = '{"verdict":"REVISE","issues":[]}'
    assert not critic.critic_node(state)["approved"]
    assert model.call_count == 2


def test_provider_outage_does_not_trigger_search(monkeypatch):
    state = dict(query="Energy", draft_report="Solar generation is projected to rise in 2040 [S1].",
                 evidence=[dict(id="S1", passage="Solar generation.", url="https://example.org")],
                 author_provider="cloudflare", verify_enabled=True, search_rounds=0,
                 verification_sources=[dict(id="V1", passage="Solar generation may rise in 2040.",
                                            url="https://example.edu")])
    monkeypatch.setattr(corroboration, "call_llm", Mock(side_effect=RuntimeError()))
    monkeypatch.setattr(critic, "call_llm", Mock(return_value='{"verdict":"APPROVE","issues":[]}'))
    result = critic.critic_node(state)
    assert result["review_status"] == "verification_incomplete"
    assert not result["search_needed"] and not result["approved"]


def test_groq_verifier_budget(monkeypatch):
    client = Mock()
    monkeypatch.setattr(llm, "_groq_client", client)
    monkeypatch.setattr(llm.settings, "groq_model", "openai/gpt-oss-20b")
    create = client.chat.completions.create
    create.return_value.choices = [Mock(message=Mock(content="[]"), finish_reason="stop")]
    llm._call_groq_once("review", "sample", 0, llm.TASK_OUTPUT_CAPS["verify"], verify=True)
    assert create.call_args.kwargs["extra_body"]["reasoning_effort"] == "low"
    assert create.call_args.kwargs["max_tokens"] == 4096


def test_hybrid_trends_reject_accessories_but_allow_direct_query():
    query = "hybrid vehicle trend in 2026"
    record = dict(title="Trending Car Floor Mats for 2026 Honda CR-V Hybrid",
                  body="Hybrid vehicle trend in 2026. Car floor mats for hybrid vehicles.",
                  url="https://shop.example.org/mats")
    sources, metrics = evidence.select_evidence([record], query)
    assert not sources and metrics["rejected_irrelevant"] == 1
    assert evidence.select_evidence([record], "2026 hybrid car floor mats")[0]
    assert "iea.org" in corroboration.domains(query)


def test_heading_edit_checks_heading_without_requiring_body(monkeypatch):
    body = "Hybrid registrations rose in 2026 [S1]."
    sources = [dict(id="S1", title="Registrations", passage=body)]
    draft = "# Registrations rose 50%\n" + body
    flags = evidence.check_draft(draft, sources)[1]
    assert any("Factual heading" in f for f in flags)
    model = Mock(return_value='{"1":"# Hybrid registrations in 2026"}')
    monkeypatch.setattr(writer, "call_llm", model)
    result, error = writer.repair(dict(query="hybrids", draft_report=draft,
                                       citation_issues=flags), sources)
    assert not error and result == "# Hybrid registrations in 2026\n" + body
    assert not evidence.check_draft(result, sources)[1]
    assert evidence.check_draft("# Hybrid registrations in 2026", sources)[1]


def test_distinct_series_can_share_forecast_period():
    draft = ("Hybrid vehicle sales in Europe rose from 12% in 2024 to 18% in 2026 [S1].\n"
             "Hybrid vehicle sales in Asia rose from 22% in 2024 to 29% in 2026 [S2].")
    sources = [dict(id="S1", passage=draft), dict(id="S2", passage=draft)]
    assert not evidence.check_draft(draft, sources)[1]


def test_chart_reuse_and_year_only_skip(monkeypatch):
    model = Mock(side_effect=AssertionError("unnecessary chart request"))
    monkeypatch.setattr(coder, "call_llm", model)
    state = dict(query="hybrid vehicle trends", evidence=[dict(id="S1", passage="2025 or 2026")])
    assert not coder.coder_node(state)["code_used"]
    state.update(has_draft=True, revision_count=1, verification_queries=["hybrid"],
                 code_used=True, code_output="Sales 10% [S1]", chart_path="existing")
    state["evidence"][0]["passage"] = "10% and 20%"
    assert coder.coder_node(state)["chart_path"] == "existing"
    state["evidence"][0]["id"] = "S2"
    assert not coder.coder_node(state)["code_used"]
