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


def test_report_baseline_fallback_and_global_id(monkeypatch):
    bad = "By 2050 water consumption will rise by 55% compared to current levels [S1]."
    other = "By 2040, 40% of people may face serious scarcity [S1]."
    evidence = [dict(id="S1", title="Study", passage=bad + " " + other)]
    draft = "# Forecasts\n" + bad + "\n" + other
    flags = check_draft(draft, evidence)[1]
    assert len(flags) == 1 and "C2" in flags[0]
    model = Mock(return_value=json.dumps({"2": bad.replace("will", "could")}))
    monkeypatch.setattr(writer, "call_llm", model)
    audit_log = {}
    fixed, reason = writer.repair(
        dict(query="Water", draft_report=draft, citation_issues=flags), evidence, audit_log
    )
    assert not reason and fixed == "# Forecasts\n" + other
    assert audit_log["omitted_projection"] == 2 and model.call_count == 2
    assert all("C2" in error and "C1" not in error for error in audit_log["rejected"])


def test_unrelated_forecast_is_not_a_baseline():
    passage = "By 2040, 40% may face scarcity. From 2000 to 2050 demand rises by 55% under the baseline scenario."
    assert not check_draft(
        "Under current policies, 40% may face scarcity by 2040 [S1].",
        [dict(id="S1", passage=passage)],
    )[1]
    assert check_draft("By 2050 demand rises by 55% [S1].", [dict(id="S1", passage=passage)])[1]


@pytest.mark.parametrize("separate", [False, True])
def test_multiple_unchanged_forecasts(monkeypatch, separate):
    lines = [
        "## Water",
        "Water availability varies by region [S1].",
        "By 2025, people could be living in stressed regions [S1].",
        "",
        "Demand will increase by 55% by 2050 compared to current levels [S1].",
        "Consumption may grow by 20-30% by 2050 relative to current levels [S1].",
    ]
    if separate:
        lines[3] = "## Forecasts"
    draft = "\n".join(lines)
    evidence = [dict(id="S1", title="Study", passage=draft)]
    flags = check_draft(draft, evidence)[1]
    assert len(flags) == 3
    edits = [dict(line=i, text=lines[i-1]) for i in (3, 5, 6)]
    monkeypatch.setattr(writer, "call_llm", Mock(return_value=json.dumps(dict(edits=edits))))
    audit = {}
    result, reason = writer.repair(
        dict(query="Water", draft_report=draft, citation_issues=flags), evidence, audit
    )
    if separate:
        assert result == draft and reason and not audit["deleted"]
    else:
        assert result == "\n".join(lines[:2]) and not reason
        assert audit["omitted_projections"] == [3, 5, 6]
        assert not audit["pending"]


def test_revision_rechecks_paraphrase_against_body(monkeypatch):
    body = "The treaty was successful in reducing production and consumption of pollutants, leading to a decline in atmospheric concentrations [S1]."
    repeated = body.replace("concentrations", "abundances")
    draft = body + "\n## Conclusion\n" + repeated + "\nMonitoring remains essential [S1]."
    evidence = [dict(id="S1", title="Study", passage=body)]
    flags = check_draft(draft, evidence)[1]
    assert any("repeat" in f for f in flags)
    model = Mock(side_effect=[
        json.dumps(dict(edits=[dict(line=3, text=repeated.replace("successful", "effective"))])),
        json.dumps(dict(edits=[dict(line=3, action="delete")]))
    ])
    monkeypatch.setattr(writer, "call_llm", model)
    audit = {}
    result, reason = writer.repair(
        dict(query="Pollution", draft_report=draft, citation_issues=flags), evidence, audit
    )
    assert not reason and audit["attempts"] == 2 and audit["deleted"] == [3]
    assert result == draft.replace(repeated + "\n", "")
