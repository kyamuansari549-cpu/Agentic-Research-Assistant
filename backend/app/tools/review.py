"""Conservative fast path for short, directly attributed definitions."""

import re
from urllib.parse import urlsplit

from app.tools.evidence import CITATION

CAUTION = re.compile(
    r"\b(?:not|no|never|unlike|but|except|however|disput\w*|controvers\w*|disagree\w*|"
    r"may|might|could|risk\w*|caus\w*|safety|hazard\w*|medic\w*|health\w*|drug\w*|"
    r"dos\w*|patient\w*|disease\w*|treat\w*|cancer|diagnos\w*|therap\w*|law\w*|legal\w*|"
    r"financ\w*|tax\w*|invest\w*|debt|loan\w*|stock\w*|insurance|bank\w*|crypto\w*)\b|\d",
    re.IGNORECASE,
)


def direct_definition(state):
    if (
        not state.get("simple_definition")
        or state.get("revision_count")
        or state.get("citation_issues")
        or state.get("code_used")
        or state.get("options", {}).get("mode") == "academic"
        or state.get("options", {}).get("format") == "comparison"
    ):
        return False
    query = state["query"].strip()
    topic = re.sub(r"^(?:what (?:is|are)|define) (?:an? |the )?", "", query, flags=re.IGNORECASE)
    topic = topic.rstrip("?").casefold()
    if not topic or CAUTION.search(query):
        return False
    sources = {s["id"]: s for s in state["evidence"]}
    if any(
        re.search(
            r"\b(not|never|incorrect|false|disputed|misconception)\b", s["passage"], re.IGNORECASE
        )
        for s in sources.values()
        if topic in s["passage"].casefold()
    ):
        return False
    lines = [line.strip() for line in state["draft_report"].splitlines() if line.strip()]
    if not 1 <= len(lines) <= 3:
        return False
    hosts = set()
    fingerprints = set()
    for line in lines:
        claim = CITATION.sub("", line).strip().strip('"“”')
        ids = CITATION.findall(line)
        if (
            not ids
            or len(claim.split()) < 4
            or len(claim.split()) > 35
            or CAUTION.search(claim)
            or not re.search(rf"\b{re.escape(topic)}\b", claim.casefold())
            or not re.search(r"\b(is|are|means|refers to)\b", claim, re.IGNORECASE)
        ):
            return False
        for number in ids:
            source = sources.get("S" + number)
            if not source:
                return False
            sentences = re.split(r"(?<=[.!?])\s+|\n+", source["passage"].strip())
            if claim not in sentences or not claim.endswith("."):
                return False
            hosts.add(urlsplit(source["url"]).hostname.removeprefix("www."))
            fingerprints.add(" ".join(claim.casefold().split()))
    # Identical copied definitions are not independent confirmation.
    return len(hosts) >= 2 and len(fingerprints) >= 2


def numbered(text):
    return "\n".join(f"{i}: {line}" for i, line in enumerate(text.splitlines(), 1))
