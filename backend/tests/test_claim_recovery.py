"""Sentence-level revision, independent checks and citation access regressions."""

import json
from unittest.mock import MagicMock, Mock

import pytest

from app.agents import critic, researcher, writer
from app.graph import finalize_node
from app.tools import corroboration, link_check, verification
from app.tools.evidence import check_draft, separate_claim_lines
from app.tools.link_check import probe

SOURCE = dict(
    id="S1",
    url="https://epa.gov/study",
    authority_score=1.0,
    title="Ozone",
    passage="Chlorine destroys stratospheric ozone. The treaty controls production of halons.",
)
STATE = dict(
    query="How does pollution affect the ozone layer?",
    evidence=[SOURCE],
    revision_count=0,
    options={"mode": "deep"},
)
APPROVE = '{"verdict":"APPROVE","issues":[]}'


def test_split_prose_preserves_citations_and_markdown():
    protected = [
        "# Overview. Example",
        "1. A sentence. Another [S1].",
        "> Note. Other.",
        "| Cell. Text |",
        "```",
        "Code. Sample.",
        "```",
    ]
    prose = "Dr. Kumar studied the U.S. West Coast. [S1] Another finding [S2]."
    result = separate_claim_lines("\n".join([*protected, prose]))
    assert result.splitlines() == [
        *protected,
        "Dr. Kumar studied the U.S. West Coast. [S1]",
        "Another finding [S2].",
    ]
    assert separate_claim_lines(result) == result


def test_uncited_neighbours_removed_after_failed_edits(monkeypatch):
    good = "The treaty controls production of halons [S1]."
    draft = f"## Synthesis\nTwo processes are linked. {good} Further work is needed."
    model = Mock(side_effect=[draft, "{}", '{"1":"Wrong target [S1]."}'])
    monkeypatch.setattr(writer, "call_llm", model)
    monkeypatch.setattr(critic, "call_llm", Mock(return_value=APPROVE))
    state = dict(STATE)
    for _ in range(2):
        state.update(writer.writer_node(state))
        state.update(critic.critic_node(state))
    result = finalize_node(state)
    assert result["quality"]["repair"]["omitted_claims"] == [2, 4]
    assert result["quality"]["omitted_claim_count"] == 2
    assert result["quality"]["claims"] == 1
    assert result["quality"]["verification"][0]["id"] == "C2"
    assert state["draft_report"] == "## Synthesis\n" + good
    assert not result["approved"] and result["review_status"] == "verification_incomplete"
    assert model.call_count == 3


def test_repaired_neighbour_gets_new_review(monkeypatch):
    bad = "Air pollution depletes the ozone layer through ground-level ozone formation."
    good = "The treaty controls production of halons [S1]."
    fixed = "Chlorine destroys stratospheric ozone [S1]."
    model = Mock(
        side_effect=[
            bad + " " + good,
            json.dumps({"1": bad[:-1] + " [S1]."}),
            json.dumps({"1": fixed}),
        ]
    )
    monkeypatch.setattr(writer, "call_llm", model)
    monkeypatch.setattr(critic, "call_llm", Mock(return_value=APPROVE))
    monkeypatch.setattr(
        verification,
        "call_llm",
        Mock(
            return_value=json.dumps(
                {"C1/S1": {"supported": True, "quote": "Chlorine destroys stratospheric ozone."}}
            )
        ),
    )
    state = dict(STATE)
    for _ in range(2):
        state.update(writer.writer_node(state))
        state.update(critic.critic_node(state))
    assert state["approved"]
    assert state["draft_report"] == fixed + "\n" + good
    assert state["quality"]["repair"]["attempts"] == 2
    assert "direct mechanism" in model.call_args.args[1]


def test_uncited_neighbour_does_not_mask_failed_causal_check(monkeypatch):
    state = dict(
        STATE,
        draft_report="No citation.\nRain causes stratospheric ozone loss [S1].",
        citation_issues=["Claim C1 needs an inline source ID."],
    )
    monkeypatch.setattr(critic, "call_llm", Mock(return_value=APPROVE))
    monkeypatch.setattr(
        verification, "call_llm", Mock(return_value='{"C2/S1":{"supported":false}}')
    )
    review = critic.critic_node(state)
    assert review["edit_lines"] == [2]
    assert not review["approved"]


def test_support_for_contribution_is_not_support_for_dominance():
    text = "Halons are primarily responsible for ozone destruction [S1]."
    assert any("ranking a cause" in f for f in check_draft(text, [SOURCE])[1])
    assert not check_draft(
        text.replace("are primarily responsible for", "contribute to"), [SOURCE]
    )[1]


def test_independent_check_uses_other_cited_authority_per_claim(monkeypatch):
    other = dict(
        SOURCE,
        id="S2",
        url="https://noaa.gov/study",
        passage="Production of halons is controlled by the treaty.",
    )
    draft = "The treaty controls halons [S1].\nHalons production is controlled [S2].\nUncited."
    answer = [
        dict(claim_id="C1", source="V_S2", verdict="supported", quote=other["passage"]),
        dict(claim_id="C2", source="V_S2", verdict="supported", quote=other["passage"]),
    ]
    model = Mock(return_value=json.dumps(answer))
    monkeypatch.setattr(corroboration, "call_llm", model)
    checks = corroboration.crosscheck(
        dict(
            STATE,
            draft_report=draft,
            evidence=[SOURCE, other],
            verify_enabled=True,
            author_provider="groq",
        )
    )
    assert [(r["claim_id"], r["verdict"]) for r in checks] == [
        ("C1", "supported"),
        ("C2", "unclear"),
    ]
    assert model.call_args.kwargs["exclude_provider"] == "groq"
    assert [c["allowed"] for c in json.loads(model.call_args.args[1])["claims"]] == [
        ["V_S2"],
        ["V_S1"],
    ]


@pytest.mark.parametrize("extra", [{"doi": "example/test"}, {"link_status": "missing"}])
def test_mirrors_and_dead_pages_do_not_count(monkeypatch, extra):
    other = dict(SOURCE, id="S2", url="https://noaa.gov/mirror", **extra)
    model = Mock()
    monkeypatch.setattr(corroboration, "call_llm", model)
    checks = corroboration.crosscheck(
        dict(
            STATE,
            draft_report="Chlorine destroys ozone [S1].",
            verify_enabled=True,
            author_provider="groq",
            evidence=[dict(SOURCE, doi="EXAMPLE/test"), other],
        )
    )
    assert not checks[0]["attempted"] and checks[0]["verdict"] == "unclear"
    model.assert_not_called()


def test_independent_checks_bounded_with_causality_first(monkeypatch):
    lines = ["The treaty covers halons [S1]."] * 12 + ["Chlorine destroys ozone [S1]."]
    other = dict(
        id="V1",
        url="https://noaa.gov/air",
        passage="The treaty restricts halons. Chlorine destroys ozone molecules.",
    )
    model = Mock(return_value="[]")
    monkeypatch.setattr(corroboration, "call_llm", model)
    checks = corroboration.crosscheck(
        dict(
            STATE,
            draft_report="\n".join(lines),
            verification_sources=[other],
            verify_enabled=True,
            author_provider="groq",
        )
    )
    batch = json.loads(model.call_args.args[1])["claims"]
    assert batch[0]["claim_id"] == "C13" and len(batch) == 12
    assert len(checks) == 13 and not checks[-1]["attempted"]
    assert not corroboration.recovery_queries(dict(STATE, draft_report="\n".join(lines)), checks)


def test_paper_checks_stay_in_scope(providers):
    result = researcher.researcher_node(
        dict(STATE, options={"mode": "academic", "scope": "papers"})
    )
    assert result["verify_enabled"]
    researcher._throttled_search.assert_not_called()


@pytest.mark.parametrize(
    "location,expected,calls",
    [
        ("/final", "reachable", 2),
        ("https://other.org/page", "reachable", 2),
        ("https://private.org/path", "redirect", 1),
        ("http://insecure.org/path", "redirect", 1),
        ("https://site.org:8443/other", "redirect", 1),
    ],
)
def test_redirects_checked_per_hop(monkeypatch, location, expected, calls):
    def addresses(host, *args):
        return [(0, 0, 0, "", ("10.0.0.7" if host == "private.org" else "8.8.8.8", 443))]

    monkeypatch.setattr(link_check.socket, "getaddrinfo", addresses)
    connect = MagicMock()
    monkeypatch.setattr(link_check.socket, "create_connection", connect)
    monkeypatch.setattr(link_check, "_context", MagicMock())
    connections = [MagicMock(), MagicMock()]
    for conn, code in zip(connections, [302, 200], strict=True):
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = code
        response.getheader.return_value = location
    monkeypatch.setattr(link_check, "HTTPSConnection", Mock(side_effect=connections))
    assert probe("https://site.org/start") == expected
    assert connect.call_count == calls
    headers = connections[0].request.call_args.kwargs["headers"]
    assert "User-Agent" in headers and "Range" not in headers
    for conn in connections[:calls]:
        conn.getresponse.return_value.__enter__.return_value.read.assert_not_called()


def test_quick_mode_withholds_uncited_prose_and_retains_review_ids():
    final = finalize_node(
        dict(
            STATE,
            draft_report="## Analysis\nNo evidence. The treaty controls halons [S1].",
            review_status="revision_limit_reached",
            critic_feedback="",
            quality={
                "claim_bindings": [
                    dict(claim_id="C2", sources=[], conflicts=[]),
                    dict(claim_id="C3", sources=[{"id": "S1"}], conflicts=[]),
                ],
                "independent_checks": [dict(claim_id="C3", verdict="supported")],
            },
        )
    )
    assert "No evidence" not in final["final_report"]
    assert "The treaty controls halons" in final["final_report"]
    assert final["quality"]["claims"] == 1
    assert final["quality"]["verification"][0]["id"] == "C3"
    assert final["quality"]["verification"][0]["verdict"] == "supported"
    assert not final["approved"]


def test_final_causal_rejection_withholds_last_bad_sentence():
    final = finalize_node(
        dict(
            STATE,
            draft_report="## Analysis\nRain causes ozone loss [S1].",
            review_status="revision_limit_reached",
            critic_feedback="",
            quality={"causal_checks": [dict(claim_id="C2", source="S1", verdict="unsupported")]},
        )
    )
    assert "Rain" not in final["final_report"] and not final["cited"]
    assert final["review_status"] == "insufficient_evidence" and not final["approved"]
    assert final["quality"]["omitted_claim_count"] == 1
    assert final["quality"]["sections"]["omitted"] == ["Analysis"]


def test_unresolved_repeated_explanation_can_be_omitted(monkeypatch):
    original = "The treaty limits halon production [S1]."
    repeat = "Manufacturing of halons is controlled by the treaty [S1]."
    state = dict(
        STATE,
        draft_report=original + "\n" + repeat,
        edit_lines=[2],
        review_actions=[dict(claim_id="C2", type="duplicate", action="delete", sources=[])],
    )
    monkeypatch.setattr(writer, "call_llm", Mock(return_value="{}"))
    result, error = writer.repair(state, state["evidence"])
    assert not error and result == original


def test_last_pass_rejects_layer_conflation_even_with_an_inline_citation():
    bad = "Pollution affects the ozone layer through the formation of ground-level ozone [S1]."
    good = "The treaty controls production of halons [S1]."
    result = finalize_node(
        dict(
            STATE,
            draft_report=bad + "\n" + good,
            review_status="approved",
            critic_feedback="",
        )
    )
    assert "ground-level" not in result["final_report"]
    assert "treaty" in result["final_report"]
    assert result["review_status"] == "citation_validation_failed"
