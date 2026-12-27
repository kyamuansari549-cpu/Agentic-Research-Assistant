import json
from unittest.mock import Mock

import pytest

from app.agents import critic, writer
from app.graph import finalize_node
from app.tools import verification
from app.tools.corroboration import outline
from app.tools.evidence import check_draft, eligible_for_research, extract_claims, quote_supports
from evaluation.source_probes import PROBES
from evaluation.support_cases import CASES
from evaluation.transfer_probes import CASES as TRANSFER


@pytest.mark.parametrize("topic,passage,bad,good", CASES + PROBES)
def test_context_pairs(topic, passage, bad, good):
    evidence = [dict(id="S1", passage=passage)]
    assert check_draft(bad + " [S1]", evidence)[1], topic
    assert not check_draft(good + " [S1]", evidence)[1], topic


def test_verifier_quote_and_author(monkeypatch):
    quote = "The retailer reported revenue of 18 million dollars."
    source = dict(id="S1", passage=quote)
    model = Mock(return_value=json.dumps({"C1/S1": {"quote": quote, "supported": True}}))
    monkeypatch.setattr(verification, "call_llm", model)
    for text, verdict in ((quote, "supported"), (quote.replace("million", "billion"), "unclear")):
        claims = extract_claims(text + " [S1]")
        row = verification.check_causal_claims(claims, [source], "cloudflare")[0]
        assert row["verdict"] == verdict
        assert bool(row["quote"]) == (verdict == "supported")
        assert model.call_args.kwargs["exclude_provider"] == "cloudflare"


def test_new_subject_independent_review(monkeypatch):
    state = dict(query="How were ancient manuscripts preserved?", options={"mode": "deep"},
                 author_provider="cloudflare", draft_report="Manuscripts were stored indoors [S1].",
                 evidence=[dict(id="S1", passage="Manuscripts were stored indoors.")], cited=["S1"])
    check = Mock(return_value=[])
    monkeypatch.setattr(critic, "crosscheck", check)
    monkeypatch.setattr(critic, "call_llm", Mock(return_value='{"verdict":"APPROVE","issues":[]}'))
    critic.critic_node(state)
    assert check.call_args.args[0]["verify_enabled"]


def test_rejected_number_withheld_without_removing_neighbour():
    s = dict(id="S1", passage="Cats sleep in groups. The study included 15 cats.", url="https://example.org")
    result = finalize_node(dict(
        evidence=[s], draft_report="Cats sleep in groups [S1]. The study included 25 cats [S1].",
        review_status="approved", critic_feedback="", revision_count=1,
    ))
    assert "25 cats" not in result["final_report"] and "in groups" in result["final_report"]
    assert result["quality"]["omitted_claim_count"] == 1
    assert not result["approved"]


@pytest.mark.parametrize("decision,keep", [("contradicted", False), ("unclear", True)])
def test_inconclusive_is_distinct_from_contradiction(decision, keep):
    result = finalize_node(dict(
        evidence=[dict(id="S1", passage="Cotton absorbs moisture.", url="https://example.org")],
        draft_report="Cotton absorbs moisture [S1].", review_status="verification_incomplete",
        quality={"independent_checks": [{"claim_id": "C1", "verdict": decision}]},
        critic_feedback="", revision_count=1,
    ))
    assert ("Cotton" in result["final_report"]) == keep
    assert not result["approved"]


def test_multiple_publishers_and_heading_cleanup():
    sources = [dict(id=f"S{i}", url=f"https://{host}/paper/{i}", passage="Coastal erosion")
               for i, host in enumerate(("example.org", "www.example.org", "ocean.edu"), 1)]
    assert outline(sources, ["Coastal erosion"])[0]["candidates"] == ["S1", "S3"]
    assert not eligible_for_research({"url": "https://blog.publisher.test/story"})
    raw = "Coastal erosion mitigation methods historical trends data"
    state = {"plan": {"search_queries": [raw], "research_angles": ["Coastal erosion trends"]}}
    assert writer._clean_headings("## " + raw + "\n" + raw, state) == "## Coastal erosion trends\n" + raw


def test_repair_must_preserve_bound(monkeypatch):
    evidence = [dict(id="S1", passage="The dam holds up to 45 million litres.", url="https://example.org")]
    bad = "The dam holds 45 million litres [S1]."
    good = "The dam holds up to 45 million litres [S1]."
    state = dict(query="Dam capacity", evidence=evidence, draft_report=bad, has_draft=True,
                 citation_issues=check_draft(bad, evidence)[1], revision_count=1, edit_lines=[1])
    model = Mock(side_effect=[json.dumps({"1": bad.replace("holds", "stores")}), json.dumps({"1": good})])
    monkeypatch.setattr(writer, "call_llm", model)
    result = writer.writer_node(state)
    assert model.call_count == 2
    assert result["draft_report"] == good and not result["citation_issues"]
    assert not quote_supports(bad, evidence[0]["passage"])


def test_negative_scope_statement_is_not_universal():
    text = "It is unclear whether this applies to all settings [S1]."
    evidence = [dict(id="S1", passage="External validity remains unknown.")]
    assert not check_draft(text, evidence)[1]


def test_coverage_requires_distinct_publishers():
    from app.tools.evidence import assess_coverage
    sources = [dict(id=f"S{i}", url=f"https://{host}/page/{i}", passage="Wind energy storage")
               for i, host in enumerate(("example.org", "library.example.org", "sample.edu"))]
    assert assess_coverage(["Wind energy storage"], sources[:2])["overall_coverage"] == "partial"
    assert assess_coverage(["Wind energy storage"], sources)["overall_coverage"] == "sufficient"


def test_direct_check_reuse_requires_identical_inputs(monkeypatch):
    passage = "The study counted 18 manuscripts."
    state = dict(query="How many manuscripts?", author_provider="cloudflare", cited=["S1"],
                 evidence=[dict(id="S1", passage=passage)], draft_report=passage + " [S1]")
    reviewer = Mock(return_value='{"verdict":"APPROVE","issues":[]}')
    direct = Mock(return_value=[dict(claim_id="C1", source="S1", verdict="supported", quote=passage)])
    monkeypatch.setattr(critic, "call_llm", reviewer)
    monkeypatch.setattr(critic, "check_causal_claims", direct)
    monkeypatch.setattr(critic, "crosscheck", Mock(return_value=[]))
    state.update(critic.critic_node(state))
    state["verification_queries"] = ["archives"]
    critic.critic_node(state)
    assert direct.call_count == 1
    state["evidence"][0]["passage"] += " The count is disputed."
    critic.critic_node(state)
    assert direct.call_count == 2


@pytest.mark.parametrize("domain,passage,incorrect", TRANSFER)
def test_transfer_rejects_or_routes_to_direct_verifier(domain, passage, incorrect, monkeypatch):
    sources = [dict(id="S1", passage=passage)]
    assert not check_draft(passage + " [S1]", sources)[1]
    draft = incorrect + " [S1]"
    if check_draft(draft, sources)[1]:
        return
    unavailable = Mock(side_effect=RuntimeError("offline"))
    monkeypatch.setattr(verification, "call_llm", unavailable)
    rows = verification.check_causal_claims(extract_claims(draft), sources, "cloudflare")
    assert rows[0]["verdict"] == "unclear" and unavailable.called, domain
    assert incorrect in unavailable.call_args.args[1] and passage in unavailable.call_args.args[1]
