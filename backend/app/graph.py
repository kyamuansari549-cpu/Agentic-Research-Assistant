"""Plan, research, analyze and review until approval or a marked draft."""

from langgraph.graph import END, StateGraph

from app.agents.coder import coder_node
from app.agents.critic import critic_node, route_after_critic
from app.agents.planner import planner_node
from app.agents.researcher import researcher_node
from app.agents.writer import writer_node
from app.state import AgentState
from app.tools.evidence import check_draft, extract_claims, render_citations, unsupported_claim_ids
from app.tools.related import related_papers
from app.tools.sections import empty_sections, omit_empty
from app.tools.verification import evidence_summary


def _withhold_unverified(draft, quality, issues):
    """Last line of defence for Quick mode, exhausted retries or a failed edit.

    Keep the original review IDs for the surviving findings. Never transfer a
    verifier's decision to another claim when removing an earlier sentence.
    """
    rejected = unsupported_claim_ids(issues, quality)
    for issue in issues:
        if "past deadline as future" in issue and issue.startswith("Claim "):
            rejected.add(issue.split()[1])
    claims = extract_claims(draft)
    removed = {
        c["claim_id"]
        for c in claims
        if not c.get("is_heading") and (not c["source_ids"] or c["claim_id"] in rejected)
    }
    if not removed:
        return draft
    # Only reconstruct a line when it contains rejected text. Group wrapped
    # prose by its original paragraph address and preserve neighbouring claims.
    lines = draft.splitlines()
    groups = {}
    for claim in claims:
        groups.setdefault(claim["line"], []).append(claim)
    starts = list(groups)
    for start, stop in zip(starts, starts[1:] + [len(lines) + 1], strict=True):
        group = groups[start]
        if not any(c["claim_id"] in removed for c in group):
            continue
        kept = [c["text"] for c in group if c["claim_id"] not in removed]
        for index in range(start - 1, stop - 1):
            lines[index] = ""
        lines[start - 1] = " ".join(kept)
    for key in ("claim_bindings", "independent_checks", "causal_checks"):
        quality[key] = [row for row in quality.get(key, []) if row["claim_id"] not in removed]
    quality["claims"] = sum(
        not c.get("is_heading") and c["claim_id"] not in removed for c in claims
    )
    quality["omitted_claim_count"] = quality.get("omitted_claim_count", 0) + len(removed)
    return "\n".join(lines).strip()


def finalize_node(state: AgentState) -> dict:
    draft, final_issues, cited = check_draft(state["draft_report"], state.get("evidence", []))
    status = state["review_status"]
    feedback = state["critic_feedback"]
    quality = dict(state.get("quality") or {})
    sections = dict(quality.get("sections") or {})
    if state.get("evidence"):
        draft = _withhold_unverified(draft, quality, final_issues)
    if quality.get("omitted_claim_count"):
        final_issues.append(
            "Some findings were removed because their sources could not be verified."
        )
        _, _, cited = check_draft(draft, state.get("evidence", []))
    empty = empty_sections(draft)
    if empty:
        draft = omit_empty(draft, empty)
        sections["omitted"] = list(dict.fromkeys([*sections.get("omitted", []), *empty.values()]))
        _, _, cited = check_draft(draft, state.get("evidence", []))
    if not draft:
        draft = "No cited findings could be retained. Try a narrower question or a new search."
        status = "insufficient_evidence"
    if sections.get("omitted"):
        final_issues.append("Missing sections: " + ", ".join(sections["omitted"]))
    if final_issues and status in {"approved", "source_matched"}:
        status = "citation_validation_failed"
    feedback = " ".join(
        [feedback, *(issue for issue in final_issues if issue not in feedback)]
    ).strip()
    quality.update(
        sections=sections,
        cited_sources=len(cited),
        strong_source_count=sum(
            s.get("authority_score", 0) >= 0.75
            for s in state.get("evidence", [])
            if s["id"] in cited
        ),
        review_status=status,
        verification=evidence_summary(quality, state.get("evidence", [])),
    )
    return {
        "options": state.get("options", {}),
        "chart_summary": state.get("code_output") if state.get("chart_path") else None,
        "related_papers": related_papers(state),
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
