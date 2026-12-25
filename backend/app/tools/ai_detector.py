"""Descriptive English writing patterns, with no inference about authorship."""
import re

STYLE_MARKERS = [
    "delve", "tapestry", "ever-evolving", "cutting-edge",
    "in today's fast-paced", "dive into", "unlock", "harness",
    "leverage", "pivotal", "multifaceted", "intricate",
    "comprehensive", "robust", "landscape", "realm",
    "it's worth noting", "it is worth noting",
    "it's important to note", "it is important to note",
    "as an ai language model", "as an ai",
]

TRANSITION_FILLERS = [
    "furthermore", "moreover", "additionally", "in addition",
    "consequently", "therefore", "thus", "hence",
    "in conclusion", "to summarize",
    "firstly", "secondly", "thirdly",
]

MIN_SENTENCES = 3
MIN_WORDS = 60

_DISCLAIMER = (
    "This English writing-style index measures repeated phrasing and sentence patterns. "
    "It cannot determine authorship or prove use of an AI tool."
)


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if len(p.strip()) > 0]


def _words(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z']+", text.lower())


def _count_phrases(low_text: str, phrases: list[str]) -> dict[str, int]:
    """Case-insensitive counts; returns {phrase: count} for hits only."""
    hits = {}
    for p in phrases:
        c = len(re.findall(r"\b" + re.escape(p) + r"\b", low_text))
        if c:
            hits[p] = c
    return hits


def _uniformity_score(sentences: list[str]) -> dict:
    lens = [len(_words(s)) for s in sentences]
    mean = sum(lens) / len(lens)
    var = sum((x - mean) ** 2 for x in lens) / len(lens)
    cv = (var ** 0.5) / mean if mean else 0.0
    score = max(0.0, min(100.0, (0.7 - cv) / 0.5 * 100.0))
    return {
        "score": round(score),
        "cv": round(cv, 2),
        "min_len": min(lens),
        "max_len": max(lens),
        "n": len(sentences),
    }


def _density_score(hits: dict[str, int], n_words: int, per_100_for_max: float) -> dict:
    total = sum(hits.values())
    per_100 = total / n_words * 100 if n_words else 0.0
    score = min(100.0, per_100 / per_100_for_max * 100.0)
    return {
        "score": round(score),
        "count": total,
        "per_100": round(per_100, 1),
        "phrases": sorted(hits, key=hits.get, reverse=True)[:6],
    }


def detect_ai_content(text: str) -> dict:
    if not text or not text.strip():
        raise ValueError("Input text is empty.")

    clean = text.strip()
    sentences = _sentences(clean)
    words = _words(clean)
    low = clean.lower()

    if len(sentences) < MIN_SENTENCES or len(words) < MIN_WORDS:
        return {
            "style_score": None,
            "signals_found": [],
            "overall_summary": (
                "Text too short for statistical analysis -- need at least "
                f"{MIN_SENTENCES} sentences and {MIN_WORDS} words."
            ),
            "disclaimer": _DISCLAIMER,
            "method": "statistical",
        }

    uni = _uniformity_score(sentences)
    markers = _density_score(_count_phrases(low, STYLE_MARKERS), len(words), 2.5)
    fillers = _density_score(_count_phrases(low, TRANSITION_FILLERS), len(words), 4.0)

    score = round(uni["score"] * 0.45 + markers["score"] * 0.35 + fillers["score"] * 0.20)

    signals = [
        {
            "signal": "Sentence-length uniformity",
            "example": (
                f"{uni['n']} sentences ranging {uni['min_len']}-{uni['max_len']} words "
                f"(variation {uni['cv']}; lower values mean more uniform lengths)"
            ),
        },
    ]
    if markers["count"]:
        signals.append({
            "signal": "Selected phrases",
            "example": f"{markers['count']} found ({markers['per_100']}/100 words): {', '.join(markers['phrases'])}",
        })
    else:
        signals.append({
            "signal": "Selected phrases",
            "example": "No selected phrases found",
        })
    if fillers["count"]:
        signals.append({
            "signal": "Transition fillers",
            "example": f"{fillers['count']} found ({fillers['per_100']}/100 words): {', '.join(fillers['phrases'])}",
        })

    return {
        "style_score": score, "signals_found": signals,
        "overall_summary": (
            f"Across {len(sentences)} sentences, the text contains {markers['count']} selected "
            f"phrases. Selected transition filler occurrences: {fillers['count']}. Higher scores reflect more "
            "uniform sentences or more frequent use of these expressions."
        ),
        "disclaimer": _DISCLAIMER,
    }
