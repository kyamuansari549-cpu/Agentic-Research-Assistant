"""Regression cases for incomplete exports, unsupported mechanisms and link availability."""

import json
from unittest.mock import MagicMock, Mock

import pytest

from app.agents import critic, writer
from app.graph import finalize_node, research_graph
from app.tools import link_check, llm, verification
from app.tools.evidence import check_draft, eligible_for_research
from app.tools.link_check import probe
from app.tools.sections import empty_sections

QUESTION = "How does air pollution affect the ozone layer?"
EVIDENCE = [
    dict(
        id="S1",
        title="Surface chemistry",
        url="https://air.test/smog",
        passage="Ground-level ozone forms in sunlight and is a component of smog.",
    ),
    dict(
        id="S2",
        title="Photochemistry",
        url="https://air.test/voc",
        passage="VOCs form aerosols that scatter and absorb sunlight, creating uncertain climate feedbacks.",
    ),
    dict(
        id="S3",
        title="Ozone layer",
        url="https://science.test/layer",
        passage="Chlorine destroys stratospheric ozone. Loss of ozone raises UV exposure. Controls on CFCs support recovery.",
    ),
]
BASE = dict(query=QUESTION, options={"mode": "deep"}, evidence=EVIDENCE, revision_count=0)
DRAFT = "Chlorine destroys stratospheric ozone [S3].\n## Consequences\n## Synthesis"
APPROVE = '{"verdict":"APPROVE","issues":[]}'


def test_parent_heading_and_empty_children():
    text = "# Report\n## Findings\nA claim [S1].\n## Impacts\n- TBD\n### Scope\n[S1]"
    assert empty_sections(text) == {4: "Impacts", 6: "Scope"}
    assert len([f for f in check_draft(DRAFT, EVIDENCE)[1] if "Empty section" in f]) == 2
    assert not check_draft("## Scope", EVIDENCE, heading_only=True)[1]


def test_original_ozone_scope_and_false_causality():
    claims = [
        "Air pollution affects the ozone layer through the formation of ground-level ozone [S1].",
        "Volatile organic compounds contribute to ozone depletion by forming aerosols that scatter sunlight [S2].",
    ]
    for text in claims:
        assert any("direct mechanism" in i for i in check_draft(text, EVIDENCE)[1])
    assert not check_draft(
        "Unlike stratospheric ozone depletion, ground-level ozone formation produces smog [S1].",
        EVIDENCE,
    )[1]
    assert not eligible_for_research({"url": "https://writer.substack.com/p/opinion"})


def test_completion_preserves_existing_text_and_rechecks_new_content(monkeypatch):
    model = Mock(
        side_effect=[
            DRAFT,
            json.dumps(
                {
                    "2": "Loss of ozone raises UV exposure [S3].",
                    "3": "Controls on CFCs support recovery [S3].",
                }
            ),
        ]
    )
    monkeypatch.setattr(writer, "call_llm", model)
    result = writer.writer_node(BASE)
    assert result["draft_report"].startswith(DRAFT.splitlines()[0])
    assert not result["quality"]["sections"]["omitted"]
    assert result["quality"]["claims"] == 3 and not result["citation_issues"]
    assert not empty_sections(result["draft_report"])
    assert model.call_count == 2


def test_failed_completion_cannot_be_approved(monkeypatch):
    model = Mock(side_effect=[DRAFT, '{"2":"An invented 99% change [S3].","3":"No citation."}'])
    monkeypatch.setattr(writer, "call_llm", model)
    monkeypatch.setattr(critic, "call_llm", Mock(return_value=APPROVE))
    monkeypatch.setattr(
        verification,
        "call_llm",
        Mock(
            return_value=json.dumps(
                {"C1/S3": dict(supported=True, quote="Chlorine destroys stratospheric ozone.")}
            )
        ),
    )
    state = {**BASE, **writer.writer_node(BASE)}
    review = critic.critic_node(state)
    assert not review["approved"]
    report = finalize_node({**state, **review})
    assert report["quality"]["sections"]["omitted"] == ["Consequences", "Synthesis"]
    assert "Missing sections" in report["critic_feedback"]
    assert "##" not in report["final_report"]
    assert model.call_count == 2


def test_final_check_guards_an_approved_draft():
    report = finalize_node(
        dict(BASE, draft_report=DRAFT, review_status="approved", critic_feedback="")
    )
    assert not report["approved"] and "## Synthesis" not in report["final_report"]


def test_surface_ozone_only_needs_retrieval(monkeypatch):
    monkeypatch.setattr(critic, "call_llm", Mock(return_value=APPROVE))
    result = critic.critic_node(
        dict(BASE, draft_report="Ground-level ozone forms in sunlight [S1].")
    )
    assert result["search_needed"] and not result["approved"] and 0 in result["edit_lines"]


@pytest.mark.parametrize(
    "decision,expected",
    [
        ({"supported": False}, "needs_review"),
        ({"supported": True, "quote": "This quotation was invented."}, "verification_incomplete"),
        ({"supported": True, "quote": "Chlorine destroys stratospheric ozone."}, "approved"),
        ({}, "verification_incomplete"),
    ],
)
def test_per_source_decisions(monkeypatch, decision, expected):
    monkeypatch.setattr(critic, "call_llm", Mock(return_value=APPROVE))
    monkeypatch.setattr(
        verification, "call_llm", Mock(return_value=json.dumps({"C1/S3": decision}))
    )
    review = critic.critic_node(dict(BASE, draft_report=DRAFT.splitlines()[0]))
    assert review["review_status"] == expected
    if expected == "needs_review":
        assert review["edit_lines"] == [1]


def test_bad_link_triggers_repair(providers, monkeypatch):
    providers.append(
        dict(
            title="Solar panel tests",
            href="https://energy.test/panel",
            body="The solar panel tests compared two different panels in a laboratory.",
        )
    )
    monkeypatch.setattr(
        link_check, "probe", lambda url: "missing" if "energy.test" in url else "reachable"
    )
    writer.call_llm.side_effect = [
        "Panel efficiency was measured [S1].",
        '{"1":"The two measured panels converted 18% and 22% of incoming light [S2]."}',
    ]
    result = research_graph.invoke({"job_id": "test", "query": "Compare panel efficiency"})
    assert result["revision_count"] == 1 and result["approved"]
    assert "energy.test" not in result["final_report"]


@pytest.mark.parametrize(
    "code,expected",
    [
        (403, "restricted"),
        (404, "missing"),
        (410, "missing"),
        (302, "redirect"),
        (206, "reachable"),
        (503, "unconfirmed"),
    ],
)
def test_link_states(monkeypatch, code, expected):
    monkeypatch.setattr(
        link_check.socket, "getaddrinfo", lambda *a: [(0, 0, 0, "", ("8.8.8.8", 443))]
    )
    sock = MagicMock()
    monkeypatch.setattr(link_check.socket, "create_connection", sock)
    monkeypatch.setattr(link_check, "_context", MagicMock())
    conn = MagicMock()
    conn.getresponse.return_value.__enter__.return_value.status = code
    monkeypatch.setattr(link_check, "HTTPSConnection", lambda *a, **k: conn)
    assert probe("https://site.org/research") == expected
    sock.assert_called_once_with(("8.8.8.8", 443), timeout=2)
    assert conn.request.call_count == 1


def test_no_private_destinations(monkeypatch):
    monkeypatch.setattr(
        link_check.socket, "getaddrinfo", lambda *a: [(0, 0, 0, "", ("127.0.0.1", 443))]
    )
    sock = Mock()
    monkeypatch.setattr(link_check.socket, "create_connection", sock)
    assert probe("https://site.org/research") == "unchecked"
    sock.assert_not_called()


def test_truncation_is_retried(monkeypatch):
    response = Mock(status_code=200)
    response.json.return_value = {
        "choices": [dict(message=dict(content="## Conclusion"), finish_reason="length")]
    }
    monkeypatch.setattr(llm.httpx, "post", Mock(return_value=response))
    with pytest.raises(llm._TransientLLMError, match="truncated"):
        llm._call_cloudflare_once("system", "report", 0, 6000)


def test_missing_citation_stays_visible_without_a_dead_link():
    result = finalize_node(
        dict(
            BASE,
            evidence=[dict(EVIDENCE[0], link_status="missing")],
            draft_report="Ground-level ozone forms in sunlight [S1].",
            review_status="approved",
            critic_feedback="",
        )
    )
    assert not result["approved"]
    assert "air.test" not in result["final_report"]
    assert "[S1] (page unavailable)" in result["final_report"]


def test_repair_creating_empty_section_gets_checked(monkeypatch):
    original = (
        "## Chemistry\nChlorine destroys stratospheric ozone [S3].\n## Impact\nRemove me [S2]."
    )
    model = Mock(side_effect=['{"4":{"action":"delete"}}', "{}"])
    monkeypatch.setattr(writer, "call_llm", model)
    state = dict(BASE, has_draft=True, revision_count=1, draft_report=original, edit_lines=[4])
    result = writer.writer_node(state)
    assert result["quality"]["sections"]["omitted"] == ["Impact"]
    assert "## Impact" not in result["draft_report"]


def test_quick_draft_no_additional_call(monkeypatch):
    model = Mock(return_value=DRAFT)
    monkeypatch.setattr(writer, "call_llm", model)
    result = writer.writer_node(dict(BASE, options={"mode": "quick"}))
    assert not result["quality"]["sections"]["attempted"]
    assert "Synthesis" in result["quality"]["sections"]["omitted"]
    model.assert_called_once()
