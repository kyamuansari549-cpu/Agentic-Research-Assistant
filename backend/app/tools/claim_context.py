"""Local checks for lost qualifications. Matching a number alone is not entailment."""

import re

_SAMPLE = re.compile(r"\b(?:survey\w*|participants?|respondents?|sampled?|interviewees?|polled|cohort)\b")
_UNIVERSAL = re.compile(r"\b(?:all|every|worldwide|globally|universally|everyone)\b")
_FORECAST = re.compile(r"\b(?:projected|forecasts?|projections?|predicted|scenario|expected to)\b")
_REALIZED = re.compile(r"\b(?:fell|grew|rose|reached|declined|increased|decreased|recorded|achieved|lost|caused|resulted in|led to)\b")
_TENTATIVE = re.compile(r"\b(?:may|might|could|would|possible|estimated|potential|propos\w*|draft|pending)\b")
_PROPOSAL = re.compile(r"\b(?:proposed|proposal|draft bill|pending legislation)\b")
_NEGATIVE = re.compile(r"\b(?:no evidence (?:of|for|that)|failed to (?:show|establish)|did not (?:prove|establish|find))\b")
_ASSERTION = re.compile(r"\b(?:prove[ds]?|establish(?:ed|es)|demonstrat(?:ed|es)|confirm(?:ed|s))\b")
_BOUNDS = (
    (r"up to|at most|no more than|as much as", "an upper bound"),
    (r"at least|no fewer than|no less than", "a lower bound"),
)


def swapped_counts(text, passage):
    """Require two explicit, reversed number/noun pairs to infer a swap."""
    def pairs(s):
        return {(count, unit) for count, unit in re.findall(r"\b(\d[\d,]*)\s+([a-z]{3,})\b", s)
                if unit not in {"and", "from", "for", "the", "with", "per", "more", "less", "than"}}

    originals = pairs(passage)
    changed = pairs(text) - originals
    return any(a != b and x != y and (a, y) in originals and (b, x) in originals
               for a, x in changed for b, y in changed)


def context_issue(text, passages, numbers, terms):
    """Use the sentence containing a value, not qualifiers from unrelated results."""
    text = text.casefold()
    sentences = [s for p in passages for s in re.split(r"(?<=[.!?])\s+", p.casefold()) if s.strip()]
    if not sentences:
        return "needs a nonempty supporting passage."
    if _ASSERTION.search(text) and not _NEGATIVE.search(text) and all(_NEGATIVE.search(s) for s in sentences):
        return "reverses a negative finding. Preserve what the study could not establish."
    if not re.search(r"\b(?:not|cannot|never|unclear|unknown|whether|no evidence)\b", text) and re.search(r"\b(?:all|every|across all)\s+(?:\w+\s+)?(?:tasks?|datasets?|settings?|populations?|industries|countries|applications?)\b", text):
        if not any(_UNIVERSAL.search(s) for s in sentences):
            return "extends a finding to all settings without direct support. Specify the tested scope."
    figures = numbers(text)
    if len(figures) >= 2 and swapped_counts(text, " ".join(passages).casefold()):
        return "swaps counts between measures. Restore each number to its original measure."
    if not figures:
        return ""
    indexed = [(s, numbers(s)) for s in sentences]
    for value in sorted(figures):
        if re.fullmatch(r"(?:19|20)\d\d", value):
            continue
        matches = [s for s, values in indexed if value in values]
        if not matches:
            continue  # Missing values are checked separately.
        if (value.endswith("%") and not _SAMPLE.search(text) and all(
            _SAMPLE.search(s) and re.search(r"\b(?:survey of|sample of|among|of those surveyed|respondents)\b", s)
            for s in matches
        )):
            return "generalizes a sample. Name the surveyed population alongside the percentage."
        if _UNIVERSAL.search(text) and all(_SAMPLE.search(s) and not _UNIVERSAL.search(s) for s in matches):
            return "generalizes a sample. Limit the statistic to the surveyed group."
        if (_REALIZED.search(text) and not (_FORECAST.search(text) or _TENTATIVE.search(text))
                and all(_FORECAST.search(s) for s in matches)):
            return "reports a projection as an observed outcome. Attribute the forecast."
        if not _TENTATIVE.search(text) and all(_PROPOSAL.search(s) for s in matches):
            return "treats a proposal as enacted. Preserve its proposed status."
        for forms, description in _BOUNDS:
            def bound(sentence, forms=forms, value=value):
                return any(value in numbers(m[1]) for m in re.finditer(
                    rf"\b(?:{forms})\s+([$€£]?\d[\d,]*(?:\.\d+)?(?:\s*(?:%|percent|per cent))?)", sentence
                ))
            if all(bound(s) for s in matches) and not bound(text):
                return f"loses {description}. Keep the source's numerical limit."
        # A metric named only alongside a different figure is a likely swap.
        if value.endswith("%") and len(matches) == 1 and len(figures) == 1:
            label = re.search(r"\d\s*(?:%|percent\b)\s+([a-z]{4,})\b", text)
            if label and label[1] not in {"were", "have", "from", "with", "more", "less", "than", "among"}:
                pattern = rf"(?:%|percent\b)\s+{re.escape(label[1])}\b"
                if not re.search(pattern, matches[0]) and any(
                    re.search(pattern, s) and any(v.endswith("%") for v in values)
                    for s, values in indexed if value not in values
                ):
                    return "assigns a percentage to a different metric. Match the named measure."
            elsewhere = {w for s, values in indexed if value not in values and any(v.endswith("%") for v in values)
                         for w in terms(s)}
            labels = {w for w in terms(text) if w.isalpha() and len(w) >= 4}
            local = terms(matches[0])
            if (labels & elsewhere) - local and not (labels & local) - elsewhere:
                return "may bind a percentage to the wrong metric. Verify the matching sentence."
    return ""
