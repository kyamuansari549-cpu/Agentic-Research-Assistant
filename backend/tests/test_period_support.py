import json

from app.tools import verification
from app.tools.evidence import check_draft, numbers


def test_short_calendar_span_is_not_a_missing_baseline():
    evidence = [dict(id="S1", passage="Demand is projected to grow by 15.8 percent between 2024 and 2034.")]
    for period in ("2024-34 decade", "2024–34"):
        assert not check_draft(f"Demand is projected to grow by 15.8 percent over the {period} [S1].", evidence)[1]
    assert check_draft("Demand is projected to grow by 15.8 percent over the 2024-35 decade [S1].", evidence)[1]
    assert numbers("2024-03-12") == {"date:2024-03-12"}
    assert numbers("1998–02") == {"1998", "2002"}


def test_missing_pair_preserves_other_checks_and_period_context(monkeypatch):
    quote = "Demand is projected to grow by 15.8 percent over this period."
    passage = "The forecast covers 2024 to 2034. " + quote
    pairs = {"C1/S1": "Demand is projected to grow by 15.8 percent between 2024 and 2034.",
             "C2/S1": "Another finding."}
    response = json.dumps({"C1/S1": {"supported": True, "quote": quote}})
    monkeypatch.setattr(verification, "call_llm", lambda *a, **k: response)
    quotes = {}
    result = verification.assess_pairs(pairs, [dict(id="S1", passage=passage)], quotes=quotes)
    assert result == {"C1/S1": "supported", "C2/S1": "unclear"}
    assert quotes["C1/S1"] == passage
    gap = passage.replace(". Demand", ". [...] Demand")
    assert verification.assess_pairs(pairs, [dict(id="S1", passage=gap)], quotes={})["C1/S1"] == "unclear"
