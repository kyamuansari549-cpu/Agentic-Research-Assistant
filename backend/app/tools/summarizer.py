"""
Summarization tool — condenses text using the Groq LLM.
Supports two length modes: brief (up to 65% of source length) and detailed (structured).
"""
from app.tools.llm import call_llm

_BRIEF_SYSTEM = """
You are a summarization assistant. Read the following text and write a
short summary in one or two sentences. Preserve uncertainty, quantities and negations. Never imply causation from association. Capture the main argument,
key findings, and any important conclusions. Do not add information
that is not in the original text.
""".strip()

_DETAILED_SYSTEM = """
You are a summarization assistant. Read the following text and produce
a structured summary with these sections:

**Overview** (1-2 sentences — the big picture)
**Key Points** (bullet list of the most important facts or arguments)
**Conclusions** (what the text concludes or recommends)

Use markdown formatting. Do not add information that is not in the
original text.
""".strip()


def summarize(text: str, mode: str = "brief") -> str:
    """
    Summarize *text*.
    *mode* is 'brief' (default) or 'detailed'.
    Returns the summary as a plain or markdown string.
    """
    if not text.strip():
        raise ValueError("Input text is empty.")

    system = _DETAILED_SYSTEM if mode == "detailed" else _BRIEF_SYSTEM
    user_prompt = f"Text to summarize:\n\n{text.strip()}"

    import re

    from app.tools.fidelity import NEGATION, UNCERTAIN, safe

    if mode == "detailed":
        return call_llm(system, user_prompt, temperature=0.3)
    source = text.strip()
    limit = min(600, int(len(source) * 0.65))
    if limit < 30:
        raise ValueError("Use at least 47 characters for a brief summary.")
    result = call_llm(system + f" Maximum {limit} characters including spaces.",
                      user_prompt, temperature=0.1).strip()
    from app.tools.evidence import numbers
    # Preserve the measurements in short studies when they fit.
    figures = numbers(source)
    if (len(result) <= limit and safe(source, result)
            and (len(figures) > 4 or figures <= numbers(result))):
        return result
    sentences = re.split(r"(?<=[.!?])\s+", source)
    chosen = []
    for i in sorted(range(len(sentences)), key=lambda i: (
        not bool(NEGATION.search(sentences[i]) or UNCERTAIN.search(sentences[i])),
        not any(ch.isdigit() for ch in sentences[i]), i
    )):
        if sum(len(sentences[j])+1 for j in chosen) + len(sentences[i]) <= limit:
            chosen.append(i)
    result = " ".join(sentences[j] for j in sorted(chosen))
    if safe(source, result) and (len(figures) > 4 or figures <= numbers(result)):
        return result
    raise ValueError("Could not shorten this passage safely. Try a longer passage or Detailed mode.")
