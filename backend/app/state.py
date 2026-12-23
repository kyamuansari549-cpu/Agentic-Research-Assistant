"""
Shared state object passed between every node in the LangGraph graph.
This is the single source of truth the whole agent team reads/writes.
"""
from typing import TypedDict


class SubTask(TypedDict):
    id: str
    description: str
    findings: str | None


class AgentState(TypedDict, total=False):
    options: dict[str, str]
    job_id: str
    query: str

    # planner output
    subtasks: list[SubTask]

    # researcher output
    sources: list[str]
    papers: list[dict]  # real papers from paper_search (title/authors/venue/year/abstract/pdf)

    # coder output
    code_used: bool
    code_output: str | None
    chart_path: str | None
    chart_summary: str | None

    # writer output
    draft_report: str
    final_report: str

    # critic output / control flow
    critic_feedback: str
    search_needed: bool
    simple_definition: bool
    edit_lines: list[int]
    has_draft: bool
    repair_failed: bool
    repair_reason: str
    approved: bool
    revision_count: int

    evidence: list[dict]
    citation_issues: list[str]
    cited: list[str]
    review_status: str
