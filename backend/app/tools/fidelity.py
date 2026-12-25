"""Conservative checks for English rewriting tasks."""
import re

from app.tools.evidence import _quantities, numbers

NEGATION = re.compile(r"\b(?:not|no|never|without|cannot|unable|neither|lack\w*|failed to)\b|n't\b", re.IGNORECASE)
UNCERTAIN = re.compile(r"\b(?:may|might|possibly|possible|suggest\w*|could|potential\w*|uncertain\w*|likely)\b", re.IGNORECASE)
CAUSAL = re.compile(r"\b(?:caused?|causes|resulted in|led to|due to|proved|demonstrated|established|confirmed|responsible for)\b", re.IGNORECASE)
QUALIFIERS = re.compile(r"\b(?:preliminary|definitive|significant\w*|randomized|controlled|conclusive|always|all|only|universally|proven)\b", re.IGNORECASE)


def safe(source, output, *, rewrite=False):
    if not output.strip():
        return False
    before, after = numbers(source), numbers(output)
    if set(_quantities(output)) - set(_quantities(source)):
        return False
    if rewrite and set(_quantities(source)) != set(_quantities(output)):
        return False
    if re.search(r"\b(?:no|without|not|never|cannot)\b.{0,42}\b(?:caus\w+|control|comparison)", source, re.IGNORECASE):
        if not re.search(r"\b(?:no|without|not|never|cannot)\b.{0,42}\b(?:caus\w+|control|comparison)", output, re.IGNORECASE):
            return False
    if rewrite and len(re.findall(r"[.!?](?:\s|$)", output)) > len(re.findall(r"[.!?](?:\s|$)", source)):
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
