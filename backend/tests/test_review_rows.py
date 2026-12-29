import json

from app.agents.critic import review_line, review_rows
from app.tools import verification
from app.tools.evidence import extract_claims
from app.usage import Usage, current


def test_review_location_with_blank_lines():
    rows = review_rows(extract_claims("## Summary\n\nSolar costs decreased [S3]."))
    assert rows[0]["kind"] == "heading"
    assert rows[1]["citations"] == ["S3"]
    assert review_line({"claim_id": "C2", "line": 1}, {"C2": 3}) == 3


def test_reuse_only_verified_identical_pairs_within_job(monkeypatch):
    calls = []

    def respond(system, data, **kwargs):
        calls.append(data)
        return json.dumps({k: {"supported": True, "sentence": 1} for k in json.loads(data)["pairs"]})

    monkeypatch.setattr(verification, "call_llm", respond)
    source = {"id": "S1", "passage": "Power demand increased by 15 percent."}
    token = current.set(Usage())
    try:
        def check(prefix="", value=15):
            claims = extract_claims(prefix + f"Power demand increased by {value} percent [S1].")
            return verification.check_causal_claims(claims, [source], "cloudflare")[0]

        assert check()["verdict"] == "supported"
        assert check("## Summary\n")["claim_id"] == "C2"
        assert len(calls) == 1
        source["passage"] += " The study ended."
        assert check()["verdict"] == "supported"
        assert check(value=16)["verdict"] == "unclear"
        assert check(value=16)["verdict"] == "unclear"
        assert len(calls) == 4
    finally:
        current.reset(token)


def test_attached_power_units_retain_precision_and_scale():
    from app.tools.evidence import numbers, quote_supports

    quote = "Annual electricity demand was 4,000kWh for a 2.9kW installation."
    assert numbers(quote) == {"4000", "2.9"}
    assert quote_supports(quote.replace("2.9kW", "2.9 kW"), quote)
    assert not quote_supports(quote.replace("2.9kW", "2.1kW"), quote)
    assert not quote_supports(quote.replace("4,000kWh", "4,000kW"), quote)


def test_verifier_array_indices_still_require_contiguous_evidence(monkeypatch):
    pair = {"C1/S1": "Solar output rose from 12 kWh to 18 kWh."}
    for index in ([1, 2], [2, 1], [True, 2], [1, 3], [], [1, 2, 3]):
        reply = json.dumps({"C1/S1": {"supported": True, "sentence": index}})
        monkeypatch.setattr(verification, "call_llm", lambda *a, response=reply, **k: response)
        for gap in (" ", " [...] "):
            passage = "Solar output was 12 kWh." + gap + "It rose to 18 kWh."
            result = verification.assess_pairs(pair, [dict(id="S1", passage=passage)], quotes={})
            assert (result["C1/S1"] == "supported") == (str(index) == "[1, 2]" and gap == " ")


def test_legacy_review_requires_a_structured_line_list():
    from app.agents.critic import _parse_critic

    assert _parse_critic("A note\n2\nReview later") is None
    assert _parse_critic("VERDICT: REVISE\nLINES: see 2 above\nFEEDBACK: clarify") is None
    assert _parse_critic("VERDICT: REVISE\nLINES: 1-99999\nFEEDBACK: clarify") is None
    result = _parse_critic("VERDICT: REVISE\nLINES: 2, 4-5\nFEEDBACK: clarify")
    assert [i["line"] for i in result["issues"]] == [2, 4, 5]
