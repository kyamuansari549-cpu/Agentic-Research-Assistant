import json
from unittest.mock import Mock

import pytest

from app.agents import critic, researcher
from app.tools import evidence, llm
from app.usage import Usage, current
from evaluation.benchmark import run_live

Q = "How pollution is affecting ozone layer"
SOURCE = dict(id="S1", title="Ozone layer", passage="The ozone layer absorbs UV.", url="https://example.org/a")


@pytest.mark.parametrize("reply", [
    dict(verdict="APPROVE", issues=["unsupported"]),
    dict(verdict="APPROVE"),
    dict(verdict="REVISE", issues=[dict(line=1)]),
    dict(verdict="SEARCH", issues=[dict(line=1)], missing_research_angles=["mechanism"]),
])
def test_no_accidental_approval(monkeypatch, reply):
    monkeypatch.setattr(critic, "call_llm", Mock(return_value=json.dumps(reply)))
    result = critic.critic_node(dict(query=Q, evidence=[SOURCE], draft_report="Claim. [S1]"))
    assert not result["approved"]


def test_surface_pollution_cannot_cover_layer():
    records = [dict(SOURCE, title="Urban ozone pollution", passage="Ozone pollution affects commuters."),
               dict(SOURCE, id="S2", title="Ground-level ozone", url="https://example.org/b",
                    passage="City ozone pollution near roads harms lung function.")]
    assert not evidence.select_evidence(records, Q, [Q], ["ozone layer"])[0]
    assert evidence.assess_coverage([Q], records, Q)["requires_more_research"]


def test_full_recovery_keeps_cited_ids():
    previous = [dict(SOURCE, id=f"S{i}", title="Ozone", passage="Ozone layer.",
                     url=f"https://example.org/{i}") for i in range(1, 16)]
    new = dict(SOURCE, title=Q, url="https://nasa.gov/ozone", passage=Q)
    merged = researcher._merge_previous(previous, [new], Q, [Q], [], 15, ["S15"])
    assert len(merged) == 15
    assert {"S15", "S16"} <= {s["id"] for s in merged}


def test_cloudflare_tokens(monkeypatch):
    response = Mock(status_code=200)
    response.json.return_value = dict(choices=[dict(message=dict(content="OK"))],
                                      usage=dict(prompt_tokens=1000, completion_tokens=200))
    monkeypatch.setattr(llm.httpx, "post", Mock(return_value=response))
    tracker = Usage()
    token = current.set(tracker)
    try:
        llm._call_cloudflare_once("system", "user", 0, 2048)
        assert tracker.summary()["tokens"] == 1200
        assert tracker.summary()["calls"] == 1
    finally:
        current.reset(token)


def test_live_comparison_without_network(monkeypatch):
    monkeypatch.setenv("ARA_BENCHMARK_LIVE", "1")
    monkeypatch.setattr(llm, "_groq_client", object())
    monkeypatch.setattr(llm, "_cloudflare_ready", lambda: True)
    a, b = [Mock(return_value='{"verdict":"APPROVE","issues":[]}') for _ in range(2)]
    monkeypatch.setattr(llm, "_call_groq_once", a)
    monkeypatch.setattr(llm, "_call_cloudflare_once", b)
    rows = run_live([dict(question=Q, evidence=[SOURCE], draft="Draft [S1]",
                          expected_verdict="APPROVE")], ["groq", "cloudflare"])
    assert len(rows) == 6 and a.call_args_list == b.call_args_list
    assert all(row["correct"] for row in rows if row["task"] == "critic")


def test_two_keywords_do_not_cover_complex_angle():
    angle = "solar panels manufacturing carbon emissions recycling lifecycle"
    sources = [dict(SOURCE, id=f"S{i}", title="Solar panels", passage="Installation guide")
               for i in range(2)]
    assert evidence.assess_coverage([angle], sources, angle)["requires_more_research"]
