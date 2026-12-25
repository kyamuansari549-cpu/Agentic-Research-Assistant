"""Test with local copies of two public PDFs and fixed model answers."""
import json
import sys
from pathlib import Path
from unittest.mock import patch

from app.tools import gap_finder
from app.tools.pdf_parser import parse_pdf

DOCS = [
    ("1706.03762", "We plan to investigate this approach further in future work.", "future work"),
    ("1810.04805", "standard language models are", "standard language models"),
]


def run(folder):
    for paper, excerpt, query in DOCS:
        data = (Path(folder) / (paper + ".pdf")).read_bytes()
        text = parse_pdf(data, paper)
        pages = text.split("--- Page ")[1:]
        page = next(p for p in pages if excerpt in " ".join(p.split()))
        number = int(page.split()[0])
        item = dict(title="Scope", description="Review the method.", type="Methodological",
                    basis="stated", quote=excerpt)
        raw = json.dumps({"gaps": [item, dict(item, quote="A fabricated quotation for regression testing.")]})
        with patch.object(gap_finder, "call_llm", return_value=raw):
            gaps = gap_finder.find_research_gaps(page)["gaps"]
        question = f"What does page {number} say about {query}?"
        answer = f"{excerpt} [p. {number}]"
        with patch.object(gap_finder, "call_llm", return_value=answer):
            good = gap_finder.chat_with_pdf(text, question)
        wrong = "Fabricated outcome 9890 [p. 999]."
        with patch.object(gap_finder, "call_llm", return_value=wrong):
            bad = gap_finder.chat_with_pdf(text, question)
        print(json.dumps(dict(paper=paper, pages=len(pages), target=number,
                              citation_kept=good["answer"] == answer,
                              bad_page_rejected=bad["answer"] != wrong,
                              quote_filter=[g["quote"] for g in gaps] == [excerpt])))


if __name__ == "__main__":
    run(sys.argv[1])
