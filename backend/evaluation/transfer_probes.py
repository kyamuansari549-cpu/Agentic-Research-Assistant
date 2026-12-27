"""Additional synthetic boundary cases prepared after the first two development sets.

A missed flag here must be caught by semantic review. No model is used by this probe.
"""
from app.tools.evidence import check_draft

CASES = [
    ("archaeology", "The vessel is at least 320 years old.", "The vessel is exactly 320 years old."),
    ("linguistics", "Among survey respondents, 61% used both languages.", "61% of all residents used both languages."),
    ("geology", "The sample weighed 17 grams.", "The sample weighed 71 grams."),
    ("musicology", "The score comprises 6 movements and 4 interludes.", "There are 4 movements and 6 interludes."),
    ("robotics", "Under ideal conditions robots can lift up to 75 kg.", "Robots routinely lift 75 kg."),
    ("archives", "The museum borrowed 12 paintings in 2010.", "The museum bought 12 paintings in 2010."),
    ("aviation", "The carrier cancelled 13 flights in summer.", "The carrier cancelled 13 flights in winter."),
    ("geography", "The river runs north.", "The river runs south."),
    ("conservation", "Population growth was projected at 8%.", "The population grew 8%."),
    ("logistics", "The warehouse stored 12 thousand items.", "The warehouse stored 12 million items."),
]


if __name__ == "__main__":
    for domain, passage, incorrect in CASES:
        print(domain, *[bool(check_draft(text + " [S1]", [dict(id="S1", passage=passage)])[1])
                        for text in (incorrect, passage)])
