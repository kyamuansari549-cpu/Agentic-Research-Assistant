"""Detect empty Markdown sections, including those left behind by line edits."""

import re

HEADING = re.compile(r"^\s*(#{1,6})(?:\s+|$)(.*)$")
PLACEHOLDER = re.compile(
    r"(?:tbd|todo|to be (?:added|completed|written)|coming soon|insert .+ here)[.!…]*",
    re.IGNORECASE,
)


def empty_sections(draft):
    """Return {one-based line: title}. A populated child counts as parent content."""
    pending = {}
    empty = {}
    for n, line in enumerate(draft.splitlines(), 1):
        match = HEADING.match(line)
        if match:
            level = len(match[1])
            for depth in list(pending):
                if depth >= level:
                    index, title = pending.pop(depth)
                    empty[index] = title
            pending[level] = (n, match[2].strip(" #") or "Untitled section")
        elif has_body(line):
            pending.clear()
    empty.update(pending.values())
    return dict(sorted(empty.items()))


def has_body(line):
    text = re.sub(r"\[S\d+\](?:\([^)]*\))?", "", line, flags=re.IGNORECASE).strip(" *_#->\t")
    return bool(re.search(r"[^\W_]", text) and not PLACEHOLDER.fullmatch(text))


def strip_placeholders(draft, empty):
    lines = []
    skipping = False
    for n, line in enumerate(draft.splitlines(), 1):
        if HEADING.match(line):
            skipping = n in empty
        elif skipping and line.strip():
            line = ""
        lines.append(line)
    return lines


def omit_empty(draft, empty):
    if not empty:
        return draft
    kept = []
    skipping = False
    for n, line in enumerate(draft.splitlines(), 1):
        if HEADING.match(line):
            skipping = n in empty
        if not skipping:
            kept.append(line)
    return "\n".join(kept).strip()
