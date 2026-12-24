import json
from unittest.mock import Mock

from app.agents import critic, writer
from app.tools.evidence import check_draft, public_link, select_evidence

SOURCES = [
    dict(
        id=f"S{i}",
        passage="Recovery is projected around 2040.",
        url=f"https://example.org/{i}",
        title="Assessment",
    )
    for i in range(1, 6)
]


def test_citation_bundle_and_repeated_projections():
    draft = (
        "Recovery is projected around 2040 under current policies in most regions [S1][S2][S3][S4].\n"
        "In most regions, current policies imply recovery is projected around 2040 [S1]."
    )
    _, issues, _ = check_draft(draft, SOURCES)
    assert any("excessive" in issue for issue in issues)
    assert any("repeat" in issue for issue in issues)


def test_no_number_support_from_title():
    source = dict(SOURCES[0], title="Assessment 2022")
    assert check_draft("Recovery in 2022 [S1].", [source])[1]


def test_malformed_link_and_topic_drift():
    assert not public_link("https://example.org/mitigationundefined")
    records = [
        dict(
            title="Tropospheric ozone and health",
            url="https://example.org/study",
            passage="Ozone layer depletion is different from pollution near roads.",
        )
    ]
    assert not select_evidence(records, "ozone layer depletion")[0]


def test_official_source_preferred_over_snapshot():
    records = [
        dict(
            title="Panel efficiency results",
            url="https://2021snapshot.epa.gov/archive",
            passage="Panel efficiency measurement in an old study.",
        ),
        dict(
            title="Panel efficiency study",
            url="https://epa.gov/study",
            passage="New panel efficiency observations from a trial.",
        ),
    ]
    assert select_evidence(records, "panel efficiency")[0][0]["domain"] == "epa.gov"


def test_search_and_repair_with_claim_id_and_blank_line(monkeypatch):
    state = dict(
        query="ozone recovery",
        draft_report="# Dates\n\nRecovery soon [S1].",
        evidence=SOURCES,
        cited=["S1"],
    )
    issue = dict(
        claim_id="C2",
        suggested_query="ozone recovery assessment",
        reason="Need projections",
        supporting_sources=["S2", "S999"],
    )
    monkeypatch.setattr(
        critic, "call_llm", Mock(return_value=json.dumps(dict(verdict="SEARCH", issues=[issue])))
    )
    review = critic.critic_node(state)
    assert review["edit_lines"] == [3]
    assert review["missing_angles"][0] == issue["suggested_query"]
    assert review["review_actions"][0]["sources"] == ["S2"]
    monkeypatch.setattr(
        writer,
        "call_llm",
        Mock(
            return_value=json.dumps(
                [dict(claim_id="C2", text="Recovery is projected around 2040 [S2].")]
            )
        ),
    )
    result, reason = writer.repair({**state, **review}, SOURCES)
    assert not reason and result.startswith("# Dates") and "2040 [S2]" in result
