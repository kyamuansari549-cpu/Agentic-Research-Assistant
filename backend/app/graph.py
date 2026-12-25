"""Plan, research, analyze and review until approval or a marked draft."""

from langgraph.graph import END, StateGraph

from app.agents.coder import coder_node
from app.agents.critic import critic_node, route_after_critic
from app.agents.planner import planner_node
from app.agents.researcher import researcher_node
from app.agents.writer import writer_node
from app.state import AgentState
from app.tools.evidence import check_draft, render_citations
from app.tools.sections import empty_sections, omit_empty
from app.tools.verification import evidence_summary


def finalize_node(state: AgentState) -> dict:
    draft, final_issues, cited = check_draft(state["draft_report"], state.get("evidence", []))
    status = state["review_status"]
    feedback = state["critic_feedback"]
    quality = dict(state.get("quality") or {})
    sections = dict(quality.get("sections") or {})
    empty = empty_sections(draft)
    if empty:
        draft = omit_empty(draft, empty) or "No complete sections could be verified."
        sections["omitted"] = list(dict.fromkeys([*sections.get("omitted", []), *empty.values()]))
        _, _, cited = check_draft(draft, state.get("evidence", []))
    if sections.get("omitted"):
        final_issues.append("Missing sections: " + ", ".join(sections["omitted"]))
    if final_issues and status in {"approved", "source_matched"}:
        status = "citation_validation_failed"
    feedback = " ".join(
        [feedback, *(issue for issue in final_issues if issue not in feedback)]
    ).strip()
    quality.update(
        sections=sections,
        review_status=status,
        verification=evidence_summary(quality, state.get("evidence", [])),
    )
    return {
        "options": state.get("options", {}),
        "chart_summary": state.get("code_output") if state.get("chart_path") else None,
        "final_report": render_citations(draft, state.get("evidence", [])),
        "chart_path": state.get("chart_path"),
        "review_status": status,
        "approved": status == "approved",
        "critic_feedback": feedback,
        "evidence": state.get("evidence", []),
        "cited": cited,
        "revision_count": state["revision_count"],
        "retrieval_metrics": state.get("retrieval_metrics", {}),
        "coverage": state.get("coverage", {}),
        "quality": quality,
        "plan": state.get("plan", {}),
    }


def build_graph():
    graph = StateGraph(AgentState)

    graph.add_node("planner", planner_node)
    graph.add_node("researcher", researcher_node)
    graph.add_node("coder", coder_node)
    graph.add_node("writer", writer_node)
    graph.add_node("critic", critic_node)
    graph.add_node("finalize", finalize_node)

    graph.set_entry_point("planner")
    graph.add_edge("planner", "researcher")
    graph.add_edge("researcher", "coder")
    graph.add_edge("coder", "writer")
    graph.add_edge("writer", "critic")

    graph.add_conditional_edges(
        "critic",
        route_after_critic,
        {"researcher": "researcher", "writer": "writer", "finalize": "finalize"},
    )
    graph.add_edge("finalize", END)

    return graph.compile()


research_graph = build_graph()
