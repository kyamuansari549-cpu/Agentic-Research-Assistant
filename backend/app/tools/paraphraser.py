"""
Paraphrasing tool — rewrites text in a chosen style using the Groq LLM.
Supports three modes: academic, casual, and concise.
"""
import re

from app.tools.fidelity import safe
from app.tools.llm import call_llm

STYLE_PROMPTS = {
    "academic": (
        "You are an academic writing assistant. Rewrite the following text "
        "in a formal, scholarly tone suitable for a research paper. Preserve "
        "all factual information and meaning. Do not add new information."
    ),
    "casual": (
        "You are a writing assistant. Rewrite the following text in a clear, "
        "friendly, conversational tone that is easy for a general audience to "
        "understand. Preserve all factual information and meaning."
    ),
    "concise": (
        "You are a writing assistant. Rewrite the following text as concisely "
        "as possible while keeping every key fact and idea. Remove all filler "
        "words and redundancy. Do not add new information."
    ),
}


def paraphrase(text: str, style: str = "academic", *, retained=None) -> str:
    """
    Paraphrase *text* in the requested *style*.
    Returns the rewritten text as a plain string.
    """
    if not text.strip():
        raise ValueError("Input text is empty.")

    style = style.lower()
    system_prompt = STYLE_PROMPTS.get(style, STYLE_PROMPTS["academic"])
    user_prompt = f"Text to rewrite:\n\n{text.strip()}"

    system_prompt += (
        " Preserve every number, unit, uncertainty, negation and causal limitation. "
        "Never infer study design, significance or preliminary status. Return only the rewrite."
    )
    boundary = r"(?<=[.!?])\s+(?=[A-Z])"
    originals = re.split(boundary, text.strip())
    partial = None
    for _ in range(2):
        result = call_llm(system_prompt, user_prompt, temperature=0.15)
        lines = re.split(boundary, result.strip())
        aligned = len(lines) == len(originals) > 1
        valid = [safe(a, b, rewrite=True) for a, b in zip(originals, lines)] if aligned else []
        if safe(text, result, rewrite=True) and all(valid):
            return result
        if aligned and retained is not None and "\n" not in text.strip():
            # Only substitute sentences with a matching position and shared subject words.
            def terms(s):
                return set(re.findall(r"[a-z]{5,}", s.lower()))

            changed = False
            kept = []
            candidate = []
            for i, (a, b, ok) in enumerate(zip(originals, lines, valid), 1):
                if ok and a != b and len(terms(a) & terms(b)) >= 2:
                    candidate.append(b)
                    changed = True
                else:
                    candidate.append(a)
                    kept.append(i)
            joined = " ".join(candidate)
            if changed and safe(text, joined, rewrite=True) and (not partial or len(kept) < len(partial[1])):
                partial = joined, kept
        system_prompt += (
            " Keep the original sentence count and order. Copy numerical phrases exactly, including "
            "digits, scales, frequency words and comparison limits. Keep negations verbatim."
        )
    if partial:
        retained.extend(partial[1])
        return partial[0]
    raise ValueError("Could not verify that the rewrite preserved the original meaning. Your text is unchanged.")
