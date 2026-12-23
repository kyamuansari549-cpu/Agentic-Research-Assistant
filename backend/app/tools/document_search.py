"""Page-aware lexical retrieval over the full local PDF session."""

import math
import re
import unicodedata
from collections import Counter

MAX_CONTEXT = 12000
CHUNK = 1500
STOP = set(
    "a an are as at by did do does for from how in is it of on page pages the this to was what which with".split()
)


def _terms(text):
    return set(re.findall(r"\w+", unicodedata.normalize("NFC", text).casefold())) - STOP


def select_passages(text, question):
    matches = list(re.finditer(r"^--- Page (\d+) ---\n", text, re.MULTILINE))
    if not matches:
        raise ValueError("The document has no readable pages.")
    pages = [
        (int(m[1]), text[m.end() : matches[i + 1].start() if i + 1 < len(matches) else None])
        for i, m in enumerate(matches)
    ]
    if len(text) <= MAX_CONTEXT:
        return text, [p[0] for p in pages], False
    terms = _terms(question)
    focus = {int(n) for n in re.findall(r"\bpages?\s+(\d+)", question, re.IGNORECASE)}
    if re.search(r"\b(last|final|conclusion|end)\b", question, re.IGNORECASE):
        focus.add(pages[-1][0])
    if re.search(r"\b(first|opening|beginning)\b", question, re.IGNORECASE):
        focus.add(pages[0][0])
    chunks = []
    frequency = Counter()
    for number, page in pages:
        for start in range(0, len(page), CHUNK - 180):
            part = page[start : start + CHUNK]
            found = _terms(part) & terms
            chunks.append((number, part, found))
            frequency.update(found)
            if start + CHUNK >= len(page):
                break

    def rank(index):
        number, _, found = chunks[index]
        relevance = sum(math.log((1 + len(chunks)) / frequency[word]) for word in found)
        return (number in focus, relevance, index == len(chunks) - 1, index == 0)

    chosen, remaining = [], MAX_CONTEXT
    for i in sorted(range(len(chunks)), key=rank, reverse=True):
        number, part, _ = chunks[i]
        section = f"--- Page {number} ---\n{part}\n\n"
        if len(section) <= remaining:
            chosen.append((i, number, section))
            remaining -= len(section)
    return (
        "".join(section for _, _, section in sorted(chosen)),
        sorted({n for _, n, _ in chosen}),
        True,
    )
