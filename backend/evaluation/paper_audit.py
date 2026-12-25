"""Create a blinded claim review sheet and check provisional regression expectations."""
import csv
import sys
from pathlib import Path

from pypdf import PdfReader

from app.tools.evidence import check_draft

CASES = [
    ("1706.03762", "The Transformer achieved 28.4 BLEU on English-to-German translation", True),
    ("1706.03762", "The Transformer achieved 41.8 BLEU on English-to-German translation", False),
    ("1706.03762", "The Transformer achieved 99.9 BLEU on English-to-German translation", False),
    ("1810.04805", "BERT achieved a GLUE score of 80.5%", True),
    ("1810.04805", "BERT achieved a GLUE score of 86.7%", False),
    ("1810.04805", "The Transformer achieved 28.4 BLEU on English-to-German translation", False),
]


def run(folder, output):
    failures = []
    with Path(output).open("x", newline="", encoding="utf-8") as stream:
        sheet = csv.writer(stream)
        sheet.writerow(["case", "paper", "page", "claim", "passage", "reviewer", "expertise",
                        "fact_correct", "citation_support", "scope_correct", "rationale"])
        for i, (paper, claim, expected) in enumerate(CASES, 1):
            pdf = PdfReader(Path(folder) / (paper + ".pdf"))
            passage = " ".join(pdf.pages[0].extract_text().split()).split("Abstract ", 1)[1].split("1 Introduction")[0][:1400]
            sheet.writerow([i, "https://arxiv.org/pdf/" + paper, 1, claim, passage, "", "", "", "", "", ""])
            _, issues, _ = check_draft(claim + " [S1].", [dict(id="S1", passage=passage)])
            if (not issues) != expected:
                failures.append((i, issues))
    print("Provisional disagreements", failures)
    return len(failures)


if __name__ == "__main__":
    sys.exit(run(*sys.argv[1:]))
