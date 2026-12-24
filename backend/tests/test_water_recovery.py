import json
from unittest.mock import Mock

import pytest

from app.agents import critic, researcher, writer
from app.tools import corroboration as audit
from app.tools.evidence import check_draft, eligible_for_research


def test_baseline_and_scenario():
    source = dict(
        id="S1",
        passage="Water demand could grow by 55% between 2000 and 2050 under the baseline scenario.",
    )
    assert check_draft("Demand will increase by 55% by 2050 from current levels [S1].", [source])[1]
    assert not check_draft(
        "Under the baseline scenario, demand may rise 55% from 2000 to 2050 [S1].", [source]
    )[1]
    assert check_draft("Demand will rise 55% from 2000 to 2050 [S1].", [source])[1]


def test_institutions_and_social_filter():
    assert "worldbank.org" in audit.domains("Water crisis in future")
    for url in ("https://www.linkedin.com/posts/a", "https://gulfnews.com/opinion/op-eds/water"):
        assert not eligible_for_research(dict(url=url))
    assert eligible_for_research(dict(url="https://www.unesco.org/water"))


@pytest.mark.parametrize("found", [True, False])
def test_missing_confirmation_retrieves_then_rechecks_without_rewriting(monkeypatch, found):
    sentence = "Global water demand is projected to increase by 2050."
    original = dict(
        id="S1",
        title="Water demand",
        url="https://example.org/water",
        passage=sentence,
        domain="example.org",
    )
    state = dict(
        query="water crisis in future",
        evidence=[original],
        cited=["S1"],
        has_draft=True,
        draft_report=sentence + " [S1]",
        search_rounds=1,
        verify_enabled=True,
        author_provider="cloudflare",
        options={"mode": "deep", "scope": "web"},
    )
    monkeypatch.setattr(critic, "call_llm", Mock(return_value='{"verdict":"APPROVE","issues":[]}'))
    first = critic.critic_node(state)
    assert critic.route_after_critic(first) == "researcher" and not first["approved"]
    assert "2050" in first["verification_queries"][0]
    passage = (
        "The water crisis study reports that global water demand is projected to increase by 2050."
    )
    results = (
        [dict(title="Water crisis projections", body=passage, href="https://worldbank.org/water")]
        if found
        else []
    )
    search = Mock(return_value=results)
    monkeypatch.setattr(researcher, "_throttled_search", search)
    monkeypatch.setattr(writer, "call_llm", Mock(side_effect=AssertionError("unnecessary rewrite")))
    state.update(first)
    state.update(researcher.researcher_node(state))
    state.update(writer.writer_node(state))
    monkeypatch.setattr(
        audit,
        "call_llm",
        Mock(
            return_value=json.dumps(
                [dict(claim_id="C1", source="V1", quote=passage, verdict="supported")]
            )
        ),
    )
    last = critic.critic_node(state)
    assert last["approved"] is found
    assert critic.route_after_critic(last) == "finalize"
    assert search.call_count == 1
    assert state["draft_report"] == sentence + " [S1]"


def test_no_pooled_numbers():
    sources = [
        dict(id="S1", passage="Consumption rose 55%."),
        dict(id="S2", passage="Outlook to 2050."),
    ]
    assert check_draft("Demand rises 55% by 2050 [S1][S2].", sources)[1]
