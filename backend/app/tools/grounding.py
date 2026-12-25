"""Conservative scope checks. Excerpts are review candidates, not entailment proofs."""
import re

COST = re.compile(r"\b(?:cheaper|less expensive|lower costs?|costs? less|undercut\w*|cost advantage\w*)\b", re.IGNORECASE)
COUNTER = re.compile(r"\b(?:not|no|cannot|doesn't|isn't|fails? to)\b.{0,45}\b(?:undercut\w*|cheaper|less expensive|cost advantage|lower costs?)\b", re.IGNORECASE)
SCOPE = re.compile(r"\b(?:only|under|if|at current|in most|in cold|in one|in a single|limited to|among|for this|assuming|compared with|relative to)\b[^.;]{0,95}", re.IGNORECASE)
RISKY = re.compile(r"\b(?:cheaper|faster|slower|effective|caus\w+|resulted in|generally|always|worldwide|globally|superior|more efficient)\b|\d", re.IGNORECASE)


def conflict(text, passage):
    """Look for opposing comparisons within a sentence, never across unrelated sentences."""
    for sentence in re.split(r"(?<=[.!?])\s+", passage):
        if _opposes(text, sentence):
            return True
    return False


def _opposes(text, passage):
    if not COST.search(text) or COUNTER.search(text) or not COUNTER.search(passage):
        return False
    def words(s):
        return set(re.findall(r"[a-z]{3,}", s.lower())) - {
            "the", "are", "and", "for", "than", "not", "cost", "costs", "cheaper", "more", "most",
        }
    common = words(text) & words(passage)
    return len(common) >= 2 or bool(common & {"lfp", "sodium", "lithium"})


def metric_mismatch(text, passages):
    """Catch a value copied from a different named metric in a multi-result passage."""
    def labels(value):
        return set(re.findall(r"\b(?:[A-Z]{2,}|[A-Z][a-z]{3,})\b", value)) - {
            "This", "That", "These", "Those", "With", "From", "When", "After", "Before",
        }

    def values(value):
        return set(re.findall(r"(?<![\w.])\d+\.\d+(?!\d)", value))

    if len(values(text)) != 1:
        return False
    figure = next(iter(values(text)))
    ambiguous = False
    for passage in passages:
        if figure not in values(passage):
            continue
        if len(values(passage)) < 2:
            return False
        parts = re.split(r"(?<=[.!?;])\s+|,\s+(?=[A-Z])", passage)
        named = labels(text) & labels(passage)
        elsewhere = set().union(*(labels(p) for p in parts if values(p) and figure not in values(p)))
        if any(not ((named & elsewhere) - labels(p)) for p in parts if figure in values(p)):
            return False
        ambiguous = True
    return ambiguous


LAYER = re.compile(r"ozone[- ]layer|stratospheric ozone|ozone (?:depletion|loss|hole)", re.IGNORECASE)
SURFACE = re.compile(r"(?:ground[- ]level|surface|tropospheric) ozone|photochemical smog", re.IGNORECASE)
AEROSOL = re.compile(r"\baerosols?\b", re.IGNORECASE)
DOMINANCE = re.compile(
    r"\b(?:primarily responsible|mainly responsible|dominant (?:cause|driver)|"
    r"(?:primary|main|leading|largest) (?:cause|driver|contributor))\b", re.IGNORECASE
)
IMPACT = re.compile(r"\b(?:deplet|destroy|destruct|reduc|damag|affect|thinn|destabiliz)\w*\b", re.IGNORECASE)
DISTINCTION = re.compile(
    r"\b(?:not|never|no|cannot|unlike|distinct|instead|whereas|different|separate|contrast)\b", re.IGNORECASE
)


def ozone_scope(text, cited):
    if not LAYER.search(text) or not IMPACT.search(text) or DISTINCTION.search(text):
        return ""
    for marker, description in ((SURFACE, "surface ozone formation"), (AEROSOL, "aerosol effects")):
        if not marker.search(text):
            continue
        if not any(
            marker.search(sentence) and LAYER.search(sentence) and IMPACT.search(sentence)
            and not DISTINCTION.search(sentence)
            for source in cited
            for sentence in re.split(r"(?<=[.!?])\s+", source["passage"])
        ):
            return (f"links {description} to stratospheric ozone depletion without a direct "
                    "mechanism in a cited sentence. Separate the processes or remove the link.")
    return ""


def scope_issue(text, cited, sources):
    """A failure requires correction. Success still needs independent review."""
    if issue := ozone_scope(text, cited):
        return issue
    if DOMINANCE.search(text) and not DISTINCTION.search(text) and not any(
        re.search(r"\b(?:dominant|primar(?:y|ily)|main(?:ly)?|leading|largest|most|majority)\b",
                  s["passage"], re.IGNORECASE)
        for s in cited
    ):
        return "needs direct support for ranking a cause. Explain its contribution without ranking it."
    if not RISKY.search(text) and not COST.search(text):
        return ""
    passages = [s["passage"] for s in cited]
    if metric_mismatch(text, passages):
        return "may assign a figure to the wrong named result. Check the cited comparison."
    if re.search(r"\bfaster\b", text, re.IGNORECASE) and re.search(r"charg\w*", text, re.IGNORECASE):
        if not any(re.search(r"faster|more quickly|shorter charging", p, re.IGNORECASE)
                   and re.search(r"charg\w*", p, re.IGNORECASE) for p in passages):
            return "needs an explicit charging speed comparison in a cited passage."
    if (re.search(r"\b(?:generally|always|universally|in all cases)\b", text, re.IGNORECASE)
            and all(re.search(r"\b(?:limited to|only in|only for|specific to|in a single)\b", p, re.IGNORECASE)
                    for p in passages)):
        return "removes a condition imposed by every cited passage."
    if COST.search(text) and not COUNTER.search(text):
        for source in sources:
            if conflict(text, source["passage"]):
                return f"must reconcile contrary cost evidence [{source['id']}] and name the comparator and conditions."
        if not any(COST.search(p) and not COUNTER.search(p) for p in passages):
            return "needs a cited passage supporting the cost comparison."
    if re.search(r"\b(?:full(?:y)? charg\w*|charg\w* (?:to )?(?:full|100%))", text, re.IGNORECASE):
        duration = re.search(r"\b\d+(?:\.\d+)?\s*(?:minutes?|mins?|hours?)\b", text, re.IGNORECASE)
        if duration and not any(
            re.search(r"(?:full(?:y)? charg\w*|charg\w* (?:to )?full|100\s*%)", sentence, re.IGNORECASE)
            and re.search(r"(?<![\d.])" + re.escape(duration[0]) + r"\b", sentence, re.IGNORECASE)
            for p in passages for sentence in re.split(r"(?<=[.!?])\s+", p)
        ):
            return "needs the full charging range and duration together in a cited passage."
    if (re.search(r"\b(?:caused|resulted in|led to)\b", text, re.IGNORECASE)
            and not re.search(r"\b(?:not|never|cannot|no evidence)\b", text, re.IGNORECASE)) and all(
        re.search(r"no control group|without a control|cannot establish|did not establish|correlation only", p, re.IGNORECASE)
        for p in passages
    ):
        return "asserts causation beyond the study design."
    if re.search(r"\b(?:worldwide|globally|universally|everywhere)\b", text, re.IGNORECASE) and all(
        re.search(r"one city|single (?:city|site|school)|local sample", p, re.IGNORECASE) for p in passages
    ):
        return "generalizes a local finding beyond the cited population."
    return ""


def bindings(claims, sources, terms):
    registry = {s["id"]: s for s in sources}
    rows = []
    for claim in claims:
        if claim.get("is_heading"):
            continue
        text = re.sub(r"\[S\d+\]", "", claim["text"]).strip()
        keys = terms(text)
        refs = []
        for key in claim["source_ids"]:
            if key not in registry:
                continue
            passage = registry[key]["passage"]
            sentences = re.split(r"(?<=[.!?])\s+", passage)
            figures = set(re.findall(r"\d+(?:\.\d+)?%?", text))
            excerpt = max(sentences, key=lambda s: (
                len(figures.intersection(re.findall(r"\d+(?:\.\d+)?%?", s))),
                len(keys & terms(s)),
            ))
            refs.append(dict(id=key, excerpt=excerpt[:480], scope=SCOPE.findall(excerpt)[:3]))
        rows.append(dict(claim_id=claim["claim_id"], line=claim["line"], text=text,
                         sources=refs, conflicts=[s["id"] for s in sources if conflict(text, s["passage"])]))
    return rows
