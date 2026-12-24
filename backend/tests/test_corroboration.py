import json
from unittest.mock import Mock

import pytest

from app.agents import critic
from app.tools import corroboration as audit
from app.tools import llm
from app.tools.evidence import check_draft
from evaluation.benchmark import run_live

quote = "Recovery is projected around 2040 under current policies."
source = dict(
    id="S1", passage="Recovery around 2040.", title="Recovery", url="https://epa.gov/page"
)
state = dict(
    query="Ozone recovery",
    evidence=[source],
    verify_enabled=True,
    author_provider="cloudflare",
    draft_report="Recovery is projected around 2040 [S1].",
    cited=["S1"],
    verification_sources=[dict(id="V1", passage=quote, url="https://unep.org/article")],
)


@pytest.mark.parametrize(
    "verdict,excerpt,expected",
    [
        ("supported", quote, "approved"),
        ("contradicted", quote, "needs_review"),
        ("supported", quote + " fabricated", "verification_incomplete"),
        ("supported", "Recovery is projected", "verification_incomplete"),
    ],
)
def test_independent_gate(monkeypatch, verdict, excerpt, expected):
    model = Mock(
        return_value=json.dumps([dict(claim_id="C1", verdict=verdict, source="V1", quote=excerpt)])
    )
    monkeypatch.setattr(audit, "call_llm", model)
    monkeypatch.setattr(critic, "call_llm", Mock(return_value='{"verdict":"APPROVE","issues":[]}'))
    result = critic.critic_node(state)
    assert model.call_args.kwargs["exclude_provider"] == "cloudflare"
    assert result["review_status"] == expected


def test_same_publisher_excluded(monkeypatch):
    monkeypatch.setattr(
        audit,
        "call_llm",
        Mock(
            return_value=json.dumps(
                [dict(claim_id="C1", verdict="supported", source="V1", quote=quote)]
            )
        ),
    )
    same = dict(
        state, verification_sources=[dict(id="V1", passage=quote, url="https://www.epa.gov/b")]
    )
    assert audit.crosscheck(same)[0]["verdict"] == "unclear"


def test_repeated_dates():
    text = "Recovery in the Arctic around 2045 and over Antarctica around 2066 [S1].\nAntarctica should recover by 2066 and Arctic ozone recovery by 2045 [S1]."
    assert any("repeats dates" in issue for issue in check_draft(text, [source])[1])


def test_pair_matrix(monkeypatch):
    monkeypatch.setenv("ARA_BENCHMARK_LIVE", "1")
    monkeypatch.setattr(llm, "_groq_client", object())
    monkeypatch.setattr(llm, "_cloudflare_ready", lambda: True)
    for provider in ["cloudflare", "groq"]:
        monkeypatch.setattr(
            llm,
            f"_call_{provider}_once",
            Mock(
                side_effect=[
                    provider + " [S1]",
                    '{"verdict":"APPROVE","issues":[]}',
                    '{"verdict":"REVISE","issues":[]}',
                ]
            ),
        )
    rows = run_live(
        [dict(question="Ozone", evidence=[source], draft="Draft", expected_verdict="APPROVE")],
        ["cloudflare", "groq"],
        paired=True,
    )
    assert len(rows) == 6 and len({r["evidence_hash"] for r in rows}) == 1
    assert len({(r["writer"], r["provider"]) for r in rows if r["task"] == "critic"}) == 4
    assert all("correct" not in r for r in rows)


def test_provider_exclusion(monkeypatch):
    monkeypatch.setattr(llm, "_cloudflare_ready", lambda: True)
    monkeypatch.setattr(llm, "_groq_client", object())
    cloud = Mock(return_value="same")
    monkeypatch.setattr(llm, "_call_cloudflare_once", cloud)
    monkeypatch.setattr(llm, "_call_groq_once", Mock(return_value="alternate"))
    assert (
        llm.call_llm("test", "claim", task="verify", exclude_provider="cloudflare") == "alternate"
    )
    cloud.assert_not_called()


def test_separate_search(providers):
    from app.agents import researcher

    providers.append(
        dict(
            href="https://www.unep.org/ozone",
            title="Ozone layer recovery",
            body="Atmospheric pollution and ozone layer depletion in the stratosphere.",
        )
    )
    r = researcher.researcher_node(
        dict(query="ozone layer pollution", options={"mode": "deep", "scope": "web"})
    )
    assert r["verify_enabled"] and r["verification_sources"][0]["id"] == "V1"
    assert all(s["id"].startswith("S") for s in r["evidence"])
    assert any("site:unep.org" in c.args[0] for c in researcher._throttled_search.call_args_list)


def test_uncited_authority_for_written_percentage(monkeypatch):
    text = "Freshwater reserves declined by 3 percent in dry regions"
    extra = dict(id="S2", authority_score=0.9, url="https://unesco.org/water", passage=text)
    sample = dict(state, verification_sources=[], evidence=[source, extra],
                  draft_report="## Water\n" + text + " [S1].")
    response = dict(claim_id="C2", verdict="supported", source="V_S2", quote=text)
    monkeypatch.setattr(audit, "call_llm", Mock(return_value=json.dumps([response])))
    assert audit.crosscheck(sample)[0]["verdict"] == "supported"
    extra["url"] = "https://www.epa.gov/water"
    assert audit.crosscheck(sample)[0]["verdict"] == "unclear"


def test_invalid_verification_is_distinct_from_missing_evidence(monkeypatch):
    monkeypatch.setattr(audit, "call_llm", Mock(return_value="truncated"))
    result = audit.crosscheck(state)[0]
    assert result["verdict"] == "unclear"
    assert result["reason"] == "Invalid verifier response."


def test_expired_forecast():
    for text, stale in [
        ("By 2020, millions could be living in dry regions", True),
        ("Millions will live in dry regions by 2020", True),
        ("Millions were projected to live in dry regions by 2020", False),
        ("Millions will live in dry regions by 2099", False),
    ]:
        issues = check_draft(text + " [S1].", [source])[1]
        assert any("past deadline" in issue for issue in issues) == stale
