"""
Follow-up questions about a finished research report.

Answers are grounded ONLY in the report text (which itself carries
citations to the source papers). If the report does not cover the
question, the model must say so plainly instead of inventing facts --
the user can then run a fresh research job on that angle.
"""
from app.tools.llm import call_llm

# Reports can be long; cap what we send to the LLM so one follow-up
# stays a single, cheap call. The head of the report holds the
# findings; references usually sit at the tail, so keep both ends.
_MAX_REPORT_CHARS = 30000
_MAX_HISTORY_TURNS = 10


def _trim_report(report_markdown: str) -> str:
    if len(report_markdown) <= _MAX_REPORT_CHARS:
        return report_markdown
    head = report_markdown[: _MAX_REPORT_CHARS * 2 // 3]
    tail = report_markdown[-(_MAX_REPORT_CHARS // 3):]
    return head + "\n\n[... middle of report trimmed ...]\n\n" + tail


def answer_follow_up(report_markdown: str, question: str, history: list) -> str:
    """
    history: list of {"role": "user"|"assistant", "content": str} turns
    from earlier follow-ups on the same report (oldest first).
    """
    turns = []
    for turn in history[-_MAX_HISTORY_TURNS:]:
        role = "User" if turn.get("role") == "user" else "Assistant"
        content = str(turn.get("content", ""))[:2000]
        if content:
            turns.append(f"{role}: {content}")
    history_block = "\n".join(turns) if turns else "(no earlier follow-ups)"

    system_prompt = (
        "You answer follow-up questions about a research report. "
        "Use ONLY the report text provided -- never add facts from your "
        "own knowledge. Keep the report's citations (e.g. [1], [2]) when "
        "you reuse a claim. If the report does not cover the question, "
        "say so clearly in one sentence and suggest running a new "
        "research query on that angle. Be concise and direct."
    )
    user_prompt = (
        f"REPORT:\n{_trim_report(report_markdown)}\n\n"
        f"EARLIER FOLLOW-UPS:\n{history_block}\n\n"
        f"NEW QUESTION: {question}"
    )
    return call_llm(system_prompt, user_prompt, temperature=0.2)
