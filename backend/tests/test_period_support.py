import json

from app.tools import verification
from app.tools.evidence import check_draft, numbers


def test_short_calendar_span_is_not_a_missing_baseline():
    evidence = [dict(id="S1", passage="Demand is projected to grow by 15.8 percent between 2024 and 2034.")]
    for period in ("2024-34 decade", "2024–34"):
        assert not check_draft(f"Demand is projected to grow by 15.8 percent over the {period} [S1].", evidence)[1]
    assert check_draft("Demand is projected to grow by 15.8 percent over the 2024-35 decade [S1].", evidence)[1]
    assert numbers("2024-03-12") == {"date:2024-03-12"}
    assert numbers("2024-34") == numbers("2024–34") == {"2024", "2034"}
    assert "2103" not in numbers("2099-03")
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


def test_numbered_evidence_requires_matching_source_and_quantity(monkeypatch):
    claim = "Solar panels reduced electricity costs by 15.8 percent."
    passage = "Solar panels reduced electricity costs by 10 percent. [...] " + claim
    sources = [dict(id="S1", passage=passage), dict(id="S2", passage="No estimate available.")]
    for index in (2, 1, True, 99, -1, None):
        def respond(system, payload, *, selected=index, **kwargs):
            assert json.loads(payload)["passages"]["S1"]["2"] == claim
            return json.dumps({key: {"supported": True, "sentence": selected} for key in pairs})

        pairs = {"C1/S1": claim, "C1/S2": claim}
        monkeypatch.setattr(verification, "call_llm", respond)
        quotes = {}
        result = verification.assess_pairs(pairs, sources, quotes=quotes)
        assert result["C1/S2"] == "unclear"
        assert result["C1/S1"] == ("supported" if index == 2 else "unclear")
        assert quotes == ({"C1/S1": claim} if index == 2 else {})


def test_repeated_document_paths_and_single_word_conflicts():
    from app.tools.evidence import public_link

    assert not public_link("https://www.eia.gov/todayinenergy/detail.php/detail.php?id=62524")
    assert public_link("https://www.eia.gov/todayinenergy/detail.php?id=62524")
    for original, changed in (("before", "after"), ("above", "below")):
        statement = f"The sensor was installed {original} the platform."
        evidence = [dict(id="S1", passage=statement)]
        assert check_draft(statement.replace(original, changed) + " [S1].", evidence)[1]
        assert not check_draft(statement + " [S1].", evidence)[1]


def test_adjacent_support_cannot_cross_missing_text(monkeypatch):
    claim = "Solar generation rose from 12 kWh to 18 kWh."
    pair = {"C1/S1": claim}
    response = json.dumps({"C1/S1": {"supported": True, "sentence": 1, "end": 2}})
    monkeypatch.setattr(verification, "call_llm", lambda *a, **k: response)
    for gap in (" ", " [...] "):
        passage = "Solar generation was 12 kWh." + gap + "It rose to 18 kWh."
        quotes = {}
        result = verification.assess_pairs(pair, [dict(id="S1", passage=passage)], quotes=quotes)
        assert result["C1/S1"] == ("supported" if gap == " " else "unclear")


def test_direction_contrast_requires_matching_subject():
    from app.tools.evidence import changed_detail

    claim = "The coastal river runs north [S1]."
    assert not changed_detail(claim, ["The inland river runs south."])
    assert changed_detail(claim, ["The coastal river runs south."])
