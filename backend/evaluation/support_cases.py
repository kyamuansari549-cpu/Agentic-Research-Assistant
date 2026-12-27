"""Controlled minimal pairs, not independent assessments of model accuracy."""
from app.tools.evidence import check_draft

# Topic, fixture passage, unsupported claim, supported paraphrase.
CASES = [
    ("education", "In a survey of 1,148 graduates, 87 percent found work within six months.",
     "87% of all graduates found work within six months.",
     "Among 1,148 surveyed graduates, 87% found work within six months."),
    ("employment", "Respondents projected a net decline of 14 million jobs across multiple trends.",
     "Employment fell by 14 million jobs.",
     "Respondents projected a decline of 14 million jobs."),
    ("transport", "A pilot linked transit use to attendance but had no control group.",
     "Transit use caused higher attendance.",
     "The pilot linked transit use to attendance."),
    ("computing", "The model reached 82% precision. A separate test measured 65% recall.",
     "The model achieved 82% recall.",
     "The model reached 82% precision."),
    ("energy", "The prototype could save up to 38% of energy under laboratory conditions.",
     "The prototype saves 38% of energy.",
     "The prototype could save up to 38% of energy under laboratory conditions."),
    ("public policy", "A proposed bill would reimburse 90% of eligible expenses.",
     "The law reimburses 90% of eligible expenses.",
     "A proposed bill would reimburse 90% of eligible expenses."),
    ("retail", "The retailer reported revenue of 18 million dollars.",
     "The retailer reported revenue of 18 billion dollars.",
     "The retailer reported revenue of 18 million dollars."),
    ("history", "In 1910 the city counted 450 schools.",
     "In 1910 the city counted 540 schools.",
     "The city counted 450 schools in 1910."),
    ("polling", "Among respondents, 23% supported the proposal.",
     "23% of people worldwide supported the proposal.",
     "Among respondents, 23% supported the proposal."),
    ("manufacturing", "The test found no evidence of higher durability.",
     "The test proved higher durability.",
     "The test found no evidence of higher durability."),
    ("ecology", "The survey recorded 23 species in a single site.",
     "There are 23 species globally.",
     "The survey recorded 23 species at one site."),
    ("astronomy", "The system contains at least 6 planets.",
     "The system contains exactly 6 planets.",
     "The system has at least 6 planets."),
]


def evaluate():
    for topic, passage, bad, good in CASES:
        evidence = [{"id": "S1", "passage": passage}]
        flagged = [bool(check_draft(text + " [S1]", evidence)[1]) for text in (bad, good)]
        yield topic, *flagged


if __name__ == "__main__":
    for row in evaluate():
        print(*row)
