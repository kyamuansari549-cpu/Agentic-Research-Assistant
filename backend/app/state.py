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
    plan: dict
    research_angles: list[str]
    subtasks: list[SubTask]

    # researcher output
    sources: list[str]
    related_papers: list[dict]
    papers: list[dict]  # real papers from paper_search (title/authors/venue/year/abstract/pdf)
    retrieval_metrics: dict
    coverage: dict
    search_rounds: int
    verification_queries: list[str]
    approved_review: dict[str, str]
    verify_enabled: bool
    verification_sources: list[dict]
    author_provider: str
    missing_angles: list[str]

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
    review_actions: list[dict]
    has_draft: bool
    repair_failed: bool
    repair_reason: str
    approved: bool
    revision_count: int

    evidence: list[dict]
    citation_issues: list[str]
    validation_issues: list[dict]
    cited: list[str]
    review_status: str
    quality: dict
