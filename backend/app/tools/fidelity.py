"""Conservative checks for English rewriting tasks."""
import re
from collections import Counter

from app.tools.evidence import _quantities, numbers

NEGATION = re.compile(r"\b(?:not|no|never|without|cannot|unable|neither|lack\w*|failed to)\b|n't\b", re.IGNORECASE)
UNCERTAIN = re.compile(r"\b(?:may|might|possibly|possible|suggest\w*|could|potential\w*|uncertain\w*|likely)\b", re.IGNORECASE)
CAUSAL = re.compile(r"\b(?:caused?|causes|resulted in|led to|due to|proved|demonstrated|established|confirmed|responsible for)\b", re.IGNORECASE)
QUALIFIERS = re.compile(r"\b(?:preliminary|definitive|significant\w*|randomized|controlled|conclusive|always|all|only|universally|proven)\b", re.IGNORECASE)


_WORDS = "zero one two three four five six seven eight nine ten".split()
_QUANTITY_WORD = re.compile(
    r"\b(" + "|".join(_WORDS) + r")(?=\s+(?:hundred|thousand|million|billion|seconds?|minutes?|hours?|days?|weeks?|years?)\b)"
)
_BOUNDS = re.compile(
    r"(?<![\w.])(?:(more than|less than|at least|at most|about|every)\s+)?"
    r"(\d+(?:[.,]\d+)*)(?:\s+(hundred|thousand|million|billion|trillion)\b)?"
)


def _comparison_text(text):
    text = re.sub(r"\ba (?=(?:million|billion|thousand)\b)", "one ", text.lower())
    text = _QUANTITY_WORD.sub(lambda m: str(_WORDS.index(m[0])), text)
    text = re.sub(r"\bover (?=\d+\s+(?:million|billion|thousand)\b)", "more than ", text)
    text = re.sub(r"\b(?:absence of|without|no) access\b", "lack of access", text)
    text = re.sub(r"\b(?:due to|owing to|because of|as a result of) (?:a )?lack of access\b",
                  "from lack of access", text)
    return re.sub(r"\b(?:do not have|don't have|have no) access\b", "lack access", text)


def safe(source, output, *, rewrite=False):
    if not output.strip():
        return False
    if rewrite:
        original_source, original_output = source, output
        source, output = map(_comparison_text, (source, output))
        if Counter(_BOUNDS.findall(source)) != Counter(_BOUNDS.findall(output)):
            return False
    before, after = numbers(source), numbers(output)
    if rewrite:
        # Preserve case-sensitive unit differences when both forms use digits.
        if (numbers(original_source) == numbers(original_output)
                and Counter(_quantities(original_source)) != Counter(_quantities(original_output))):
            return False
    if set(_quantities(output)) - set(_quantities(source)):
        return False
    if rewrite and set(_quantities(source)) != set(_quantities(output)):
        return False
    if re.search(r"\b(?:no|without|not|never|cannot)\b.{0,42}\b(?:caus\w+|control|comparison)", source, re.IGNORECASE):
        if not re.search(r"\b(?:no|without|not|never|cannot)\b.{0,42}\b(?:caus\w+|control|comparison)", output, re.IGNORECASE):
            return False
    if rewrite:
        # Permit splitting a coordinated sentence at an existing numeric clause.
        def sentences(text):
            return len(re.findall(r"[.!?](?:\s|$)", text))

        splits = len(re.findall(r"[,;]\s+(?:and\s+)?(?:every\s+)?\d+\b", source))
        numeric_starts = len(re.findall(r"[.!?]\s+(?:every\s+)?\d+\b", output))
        if sentences(output) > sentences(source) + min(splits, numeric_starts):
            return False
    if after - before or (rewrite and before != after):
        return False
    if (NEGATION.search(source) is not None) != (NEGATION.search(output) is not None):
        return False
    if UNCERTAIN.search(source) and not UNCERTAIN.search(output):
        return False
    for pattern in (QUALIFIERS, CAUSAL):
        if set(pattern.findall(output.lower())) - set(pattern.findall(source.lower())):
            return False
    for pattern in (r"increas\w*|rose|grew|higher", r"decreas\w*|fell|lower|reduc\w*"):
        if re.search(r"\b(" + pattern + r")\b", output, re.IGNORECASE) and not re.search(
            r"\b(" + pattern + r")\b", source, re.IGNORECASE
        ):
            return False
    return True
