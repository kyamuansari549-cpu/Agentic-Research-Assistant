import io
import json
from unittest.mock import Mock

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.agents import critic, writer
from app.config import settings
from app.tools import ai_detector, gap_finder, paraphraser, plagiarism_checker, summarizer
from app.tools.evidence import check_draft
from app.tools.pdf_parser import parse_pdf
from evaluation.replay import CASES, run


@pytest.mark.parametrize("case", CASES)
def test_draft_decisions(case):
    row, _ = run(case)
    assert row["correct"]


def test_scope_repair_and_second_review(monkeypatch):
    question, claim, passage, counter, _ = CASES[0]
    evidence = [
        dict(id="S13", passage=passage, title="Survey"),
        dict(id="S2", passage=counter, title="Assessment"),
    ]
    state = dict(query=question, evidence=evidence, options={"mode": "deep"})
    corrected = counter.rstrip(".") + " [S2]."
    model = Mock(side_effect=[claim + " [S13].",
                              json.dumps({"1": claim + " in general [S13]."}),
                              json.dumps({"1": corrected})])
    monkeypatch.setattr(writer, "call_llm", model)
    state.update(writer.writer_node(state))
    assert state["quality"]["claim_bindings"][0]["conflicts"] == ["S2"]
    state.update(critic.critic_node(state))
    assert not state["approved"] and state["edit_lines"] == [1]
    state.update(writer.writer_node(state))
    assert state["draft_report"] == corrected
    assert len(state["quality"]["repair"]["rejected"]) == 1
    reviewer = Mock(return_value='{"verdict":"APPROVE","issues":[]}')
    monkeypatch.setattr(critic, "call_llm", reviewer)
    assert critic.critic_node(state)["approved"]
    assert corrected in reviewer.call_args.args[1]
    assert check_draft("Sodium-ion batteries charge faster [S13].", evidence)[1]


STUDY = ("The small study found that the treatment might reduce symptoms, "
         "but it did not establish causation. Further research is needed.")


@pytest.mark.parametrize("bad", [STUDY.replace("small", "preliminary"), STUDY.replace("might", "will"),
                                STUDY.replace("did not establish", "established"), STUDY + " 12 participants."])
def test_qualifiers(monkeypatch, bad):
    good = STUDY.replace("found", "reported")
    monkeypatch.setattr(paraphraser, "call_llm", Mock(side_effect=[bad, good]))
    assert paraphraser.paraphrase(STUDY) == good


def test_academic_water_rewrite(monkeypatch):
    source = (
        "More than 1 million people die each year from lack of access to safe water and sanitation, "
        "and every 2 minutes a child dies from a water or sanitation-related disease. "
        "Access to safe water and sanitation improves health and helps families protect themselves from illness and disease. "
        "It means reduced child and maternal mortality rates. It means improved hygiene, privacy, and safety for women and girls. "
        "It means reduced physical injury from constant lifting and carrying heavy loads of water. "
        "Now more than ever, access to safe water is critical to the health of families around the world."
    )
    good = source.replace("from lack", "due to a lack").replace("It means improved", "It improves").replace(
        "It means reduced", "It reduces")
    model = Mock(return_value=good)
    monkeypatch.setattr(paraphraser, "call_llm", model)
    retained = []
    assert paraphraser.paraphrase(source, retained=retained) == good
    assert not retained and model.call_count == 1
    model.return_value = good.replace("2 minutes", "3 minutes")
    result = paraphraser.paraphrase(source, retained=retained)
    assert "2 minutes" in result and "3 minutes" not in result
    assert "It reduces" in result and 1 in retained
    model.return_value = source.replace("2 minutes", "3 minutes")
    with pytest.raises(ValueError):
        paraphraser.paraphrase(source, retained=[])


def test_casual_water_rewrite(monkeypatch):
    source = (
        "More than 1 million people die each year from lack of access to safe water and sanitation, "
        "and every 2 minutes a child dies from a water or sanitation-related disease. "
        "Access to safe water and sanitation improves health and helps families protect themselves from illness and disease."
    )
    good = (
        "Over a million people die each year because they don't have access to safe water and sanitation. "
        "Every two minutes, a child dies from a water or sanitation-related disease. "
        "Safe water and sanitation improve health and help families protect themselves from illness and disease."
    )
    for old, new in [("million", "billion"), ("Over a", "One"), ("two", "three"),
                     ("minutes", "hours"), ("Every", "In")]:
        model = Mock(side_effect=[good.replace(old, new), good])
        monkeypatch.setattr(paraphraser, "call_llm", model)
        assert paraphraser.paraphrase(source, "casual") == good
        assert model.call_count == 2


@pytest.mark.parametrize("size", [1, 40])
def test_bus_summary(monkeypatch, size):
    source = ("Daily ridership rose from 100 to 130. Costs rose 20%. There was no control group. "
              + "The local trial covered a single city and evaluated changes during the spring season. " * size)
    for answer in [source * 2, "The trial resulted in 130 riders. No control group.",
                   "Ridership rose to 900. No control group.", "Ridership rose to 130."]:
        monkeypatch.setattr(summarizer, "call_llm", Mock(return_value=answer))
        result = summarizer.summarize(source)
        assert len(result) <= min(600, len(source) * .65)
        assert all(item in result for item in ["100", "130", "20%", "no control group"])
        assert "resulted in" not in result


def test_repeated_filler_and_limits():
    text = "However, the small group recorded a separate observation for each person in the study every day for two weeks. " * 3
    result = ai_detector.detect_ai_content(text + "In conclusion, uncertainty remains.")
    assert result == ai_detector.detect_ai_content(text + "In conclusion, uncertainty remains.")
    assert "occurrences: 1." in result["overall_summary"] and "authorship" in result["disclaimer"]
    assert ai_detector.detect_ai_content("Only one sentence.")["style_score"] is None


def test_search_coverage(monkeypatch):
    original = "It is a truth universally acknowledged, that a single man in possession of a good fortune, must be in want of a wife."
    similar = "Some believe that every wealthy unmarried man must want to marry."
    monkeypatch.setattr(settings, "tavily_api_key", "fixture")
    monkeypatch.setattr(plagiarism_checker, "_wikipedia", lambda s: [("https://example.org", original)])
    monkeypatch.setattr(plagiarism_checker, "_tavily", lambda *args: [])
    assert plagiarism_checker.check_plagiarism(original)["originality_score"] == 0
    result = plagiarism_checker.check_plagiarism(similar)
    assert result["originality_score"] == 100 and "cannot prove originality" in result["disclaimer"]
    monkeypatch.setattr(settings, "tavily_api_key", "")
    assert plagiarism_checker.check_plagiarism(similar)["originality_score"] is None


def test_gap_quotes(monkeypatch):
    quotes = ["There was no control group.", "We studied one city.", "Invented sentence."]
    rows = [dict(basis="stated", quote=q, title="Scope", description="Scope", type="Empirical") for q in quotes]
    monkeypatch.setattr(gap_finder, "call_llm", Mock(return_value=json.dumps(dict(gaps=rows))))
    result = gap_finder.find_research_gaps(" ".join(quotes[:2]))
    assert [g["basis"] for g in result["gaps"]] == ["stated", "inferred"]


def pdf_bytes(pages=1, image=False):
    pdf = PdfWriter()
    for _ in range(pages):
        page = pdf.add_blank_page(width=72, height=72)
    if image:
        stream = DecodedStreamObject()
        stream.set_data(b"q 72 0 0 72 0 0 cm BI /W 1 /H 1 /CS /RGB /BPC 8 ID \xff\xff\xff EI Q")
        page[NameObject("/Contents")] = pdf._add_object(stream)
        page[NameObject("/Resources")] = DictionaryObject()
    buf = io.BytesIO()
    pdf.write(buf)
    return buf.getvalue()


def test_pdf_boundaries():
    with pytest.raises(ValueError, match="500"):
        parse_pdf(pdf_bytes(501), "large.pdf")
    with pytest.raises(ValueError, match="scanned"):
        parse_pdf(pdf_bytes(image=True), "scan.pdf")
    with pytest.raises(ValueError):
        parse_pdf(b"not a PDF", "bad.pdf")


@pytest.mark.parametrize("answer,valid", [
    ("Daily ridership reached 130 [p. 2].", True),
    ("Daily ridership reached 130 [p. 1].", False),
    ("Daily ridership reached 170 [p. 2].", False),
    ("The trial cost five million dollars [p. 4].", False),
    ("No answer available.", False),
])
def test_page_binding(monkeypatch, answer, valid):
    monkeypatch.setattr(gap_finder, "call_llm", Mock(return_value=answer))
    text = "--- Page 1 ---\nIntroduction\n--- Page 2 ---\nDaily ridership reached 130."
    result = gap_finder.chat_with_pdf(text, "What did the trial report?")
    assert (result["answer"] == answer) == valid
