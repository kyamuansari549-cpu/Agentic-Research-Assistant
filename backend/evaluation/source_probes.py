"""Small source-based probes. Passages are manual paraphrases, not original quotes."""
from app.tools.evidence import check_draft

PROBES = [
    ("https://agriculturedegree.org/rankings/",
     "In a survey of 1,148 graduates, 87 percent found employment within six months.",
     "87% of graduates found work within six months.",
     "Among 1,148 surveyed graduates, 87% found employment within six months."),
    ("https://www.weforum.org/publications/the-future-of-jobs-report-2023",
     "The survey projected a net reduction of 14 million jobs across multiple labour market shifts.",
     "AI alone caused employment losses of 14 million jobs.",
     "The survey projected a net reduction of 14 million jobs across multiple shifts."),
    ("https://www.iea.org/commentaries/sodium-ion-battery-momentum-grows-but-challenges-remain",
     "At current lithium prices, sodium-ion batteries do not undercut LFP costs in most applications.",
     "Sodium-ion batteries are cheaper than LFP in most applications.",
     "At current lithium prices sodium-ion batteries do not undercut LFP costs in most applications."),
    ("https://aclanthology.org/2023.emnlp-main.398/",
     "On ELI5 even the best systems lacked complete citation support half the time.",
     "All systems on every task lacked complete citation support half the time.",
     "Even the best systems on ELI5 lacked complete citation support half the time."),
    ("https://arxiv.org/abs/2506.11763",
     "Domain experts wrote 100 tasks in 22 fields.",
     "Experts wrote 22 tasks across 100 fields.",
     "Experts wrote 100 tasks across 22 fields."),
    ("https://aclanthology.org/2023.emnlp-main.741/",
     "In the evaluation of biographies, ChatGPT received a FActScore of 58%.",
     "ChatGPT has an overall factual accuracy of 58% on all tasks.",
     "ChatGPT received a FActScore of 58% in the biography evaluation."),
]


if __name__ == "__main__":
    for url, passage, bad, good in PROBES:
        print(url, *[bool(check_draft(text + " [S1]", [dict(id="S1", passage=passage)])[1])
                     for text in (bad, good)])
