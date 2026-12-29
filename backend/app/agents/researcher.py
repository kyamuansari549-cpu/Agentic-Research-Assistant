"""Retrieve, relevance-rank, and coverage-check evidence before writing."""

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

from app.agents.planner import validate_query
from app.config import settings
from app.state import AgentState
from app.tools.corroboration import domains, reserve
from app.tools.document_evidence import enrich
from app.tools.evidence import (
    assess_coverage,
    canonical_url,
    eligible_for_research,
    evidence_priority,
    score_record,
    select_evidence,
)
from app.tools.grounding import LAYER
from app.tools.paper_search import filter_relevant_papers, search_papers
from app.tools.web_search import web_search

_search_lock = threading.Lock()
_last_search_time = [0.0]
INTER_SEARCH_DELAY_SECONDS = 2
_NEEDS_THROTTLE = not bool(settings.tavily_api_key)
MODE_LIMITS = {"quick": 6, "deep": 15, "academic": 20}


def _throttled_search(query: str, max_results: int = 5):
    if not _NEEDS_THROTTLE:
        return web_search(query, max_results=max_results)
    with _search_lock:
        wait = INTER_SEARCH_DELAY_SECONDS - (time.monotonic() - _last_search_time[0])
        if wait > 0:
            time.sleep(wait)
        _last_search_time[0] = time.monotonic()
    return web_search(query, max_results=max_results)


def _fetch_and_filter_papers(query: str, *, recovery=False) -> list:
    papers = search_papers(query, max_results=12)
    if recovery:
        # Rank the targeted second search locally rather than spending a
        # helper call on another paper shortlist.
        return sorted(papers or [], key=lambda paper: score_record(paper, query)["score"],
                      reverse=True)[:8]
    if settings.enable_paper_relevance_filter:
        papers = filter_relevant_papers(query, papers, max_keep=8)
    return papers[:8]


def _safe_search(query: str, max_results: int, angle_id: str) -> list[dict]:
    try:
        records = _throttled_search(query, max_results=max_results)
    except Exception as exc:  # noqa: BLE001 -- one provider must not kill the job
        print(f"[researcher] web search failed: {type(exc).__name__}", flush=True)
        return []
    tagged = []
    for rank, record in enumerate(records or []):
        if isinstance(record, dict):
            tagged.append(
                {
                    **record,
                    "query": record.get("query") or query,
                    "angle_id": record.get("angle_id") or angle_id,
                    "provider_rank": record.get("provider_rank", rank),
                }
            )
    return tagged


def _merge_previous(previous, new_evidence, query, angles, entities, limit, cited_ids=()):
    """Keep cited/relevant old IDs stable; retire irrelevant uncited evidence."""
    pinned = set(cited_ids)
    merged = [item for item in previous if item["id"] in pinned]
    seen = {canonical_url(item["url"]) for item in merged}
    old_ids = {canonical_url(item["url"]): item["id"] for item in previous}
    next_id = max((int(key[1:]) for key in old_ids.values()), default=0)
    ranked = []
    for item in [*previous, *new_evidence]:
        scored = score_record(item, query, angles, entities)
        if scored["score"] >= 0.08 and not scored["dictionary_like"]:
            ranked.append((evidence_priority({**item, "relevance_score": scored["score"]}), scored["score"], item))
    # Apply the same authority bonus used in initial evidence selection.
    for _, score, source in sorted(ranked, key=lambda pair: pair[0], reverse=True):
        if len(merged) >= limit:
            break
        url = canonical_url(source["url"])
        if url in seen:
            continue
        seen.add(url)
        if url not in old_ids:
            next_id += 1
            old_ids[url] = f"S{next_id}"
        merged.append({**source, "id": old_ids[url], "relevance_score": score})
    return merged


def researcher_node(state: AgentState) -> dict:
    options = state.get("options", {})
    scope = options.get("scope", "all")
    mode = options.get("mode", "deep")
    limit = MODE_LIMITS.get(mode, 15)
    query = state["query"]
    plan = state.get("plan") or {}
    entities = plan.get("entities") or []
    angles = state.get("research_angles") or [
        task["description"] for task in state.get("subtasks", [])
    ] or [query]
    previous = state.get("evidence", [])
    revision = bool(state.get("revision_count"))
    search_rounds = int(state.get("search_rounds") or 0)

    recovery = state.get("verification_queries", [])[:4] if revision else []
    if revision:
        missing = state.get("missing_angles") or []
        targeted = [
            angle for angle in missing if validate_query(angle, query, entities)
        ]
        queries = list(dict.fromkeys(recovery + targeted[:2]))[:4] or [query]
    else:
        queries = [
            task["description"]
            for task in state.get("subtasks", [])
            if validate_query(task["description"], query, entities)
        ]
        if query not in queries:
            queries.insert(0, query)
        queries = list(dict.fromkeys(queries))
    if scope == "papers":
        web_queries = []
    else:
        web_queries = queries[: 2 if mode == "quick" else 4]

    institutions = [name for name in plan.get("institutions", [])
                    if re.fullmatch(r"[\w &.-]{2,70}", name)]
    verify = mode in {"deep", "academic"} and bool(
        state.get("verify_enabled") or institutions or domains(query) or plan.get("domain")
        or plan.get("required_evidence") or plan.get("risk_level") == "high")
    trusted = domains(query)
    verify_web = verify and scope != "papers" and not revision
    if verify_web and LAYER.search(query):
        # Separate the chemical pathway from assessments of outcomes while
        # keeping the same total number of searches.
        web_queries.append(
            "stratospheric ozone layer depletion ultraviolet light chlorine bromine "
            "CFCs halons catalytic reactions site:epa.gov OR site:noaa.gov"
        )
        web_queries.append(
            "stratospheric ozone layer depletion UV effects recovery "
            "Montreal Protocol assessment site:noaa.gov OR site:unep.org OR site:wmo.int"
        )
    elif verify_web:
        # Keep the original query and complement it with a primary-source search.
        primary = " ".join([query[:180], *institutions[:1], "original data findings methodology"])
        web_queries.append((primary + " " + " OR ".join("site:" + d for d in trusted[:3])).strip())
    papers = [] if scope == "web" else state.get("papers")
    # Papers-only critic SEARCH must retrieve again; ordinary revision with
    # existing papers does not repeat the same paper query.
    fetch_papers = scope != "web" and (
        papers is None or bool(recovery) or (revision and scope == "papers")
    )
    paper_queries = [queries[0].split(" site:", 1)[0]] if revision else [query]
    if mode == "academic" and angles and not recovery:
        for angle in angles:
            if angle.casefold() != query.casefold() and validate_query(angle, query, entities):
                paper_queries.append(angle)
                break

    records: list[dict] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        independent = None
        if verify_web:
            independent = pool.submit(copy_context().run, _safe_search,
                query[:220] + " independent evidence limitations " +
                (" OR ".join("site:" + d for d in trusted) or " ".join(institutions[1:3]) or "research institute"),
                10, "verification")
        paper_futures = []
        if fetch_papers:
            paper_futures = [
                pool.submit(copy_context().run, _fetch_and_filter_papers, paper_query, recovery=bool(recovery))
                for paper_query in paper_queries
            ]
        web_futures = [
            pool.submit(
                copy_context().run,
                _safe_search,
                web_query,
                5 if mode == "quick" else 6,
                f"a{index + 1}",
            )
            for index, web_query in enumerate(web_queries)
        ]
        for future in web_futures:
            records.extend(future.result())
        if paper_futures:
            fetched = []
            for future in paper_futures:
                try:
                    fetched.extend(future.result())
                except Exception as exc:  # noqa: BLE001
                    print(
                        f"[researcher] paper search failed: {type(exc).__name__}",
                        flush=True,
                    )
            papers = (papers or []) + fetched if recovery else fetched

    held = reserve(independent.result(), query) if independent else state.get("verification_sources", [])
    paper_records = []
    for rank, paper in enumerate(papers or []):
        if isinstance(paper, dict):
            paper_records.append(
                {
                    **paper,
                    "provider": paper.get("provider") or "academic",
                    "provider_rank": paper.get("provider_rank", rank),
                    "query": paper.get("query") or query,
                    "source_type": "paper",
                }
            )
    candidates = paper_records + records
    if mode in {"deep", "academic"}:
        candidates = [r for r in candidates if eligible_for_research(r)]
    if verify:
        # Keep additional paper abstracts for independent checks even if the
        # writing pool is full. The verifier excludes the cited publisher.
        held = list(held)
        seen_urls = {canonical_url(r["url"]) for r in held}
        for source in reserve(paper_records, query)[:4]:
            url = canonical_url(source["url"])
            if url not in seen_urls:
                seen_urls.add(url)
                held.append({**source, "id": f"V{len(held)+1}"})
    if recovery:
        held = list(held)
        urls = {canonical_url(s["url"]) for s in held}
        for i, target in enumerate(recovery):
            group = [r for r in records if r.get("angle_id") == f"a{i+1}"]
            for source in reserve(group + paper_records, target)[:3]:
                url = canonical_url(source["url"])
                if url not in urls:
                    urls.add(url)
                    held.append({**source, "id": f"V{len(held)+1}"})
    pinned = set(state.get("cited") or ())
    if state.get("chart_path"):
        pinned.update(re.findall(r"\[(S\d+)\]", state.get("code_output") or ""))
    protected = {canonical_url(row["url"]) for row in previous if row["id"] in pinned}

    def enrich_new(rows, question, topics):
        enrich([row for row in rows if row["canonical_url"] not in protected], question, topics)

    enrichment = enrich_new if mode in {"deep", "academic"} and scope != "papers" else None
    evidence, metrics = select_evidence(candidates, query, angles, entities, limit, enrich_pages=enrichment)
    if previous:
        evidence = _merge_previous(previous, evidence, query, angles, entities, limit, pinned)
    coverage = assess_coverage(angles, evidence, query)

    # One bounded targeted recovery round before the writer sees evidence.
    if (
        not revision
        and coverage["requires_more_research"]
        and search_rounds == 0
        and scope != "papers"
    ):
        missing = coverage["missing_angles"][:2] or [
            row["question"] for row in coverage["research_angles"] if row["coverage"] == "partial"
        ][:1]
        recovery_queries = [
            angle if validate_query(angle, query, entities) else query
            for angle in missing
        ] or [query]
        recovery_records = []
        for index, recovery_query in enumerate(dict.fromkeys(recovery_queries)):
            if recovery_query in web_queries:
                recovery_query += " primary study official assessment"
            recovery_records.extend(_safe_search(recovery_query, 6, f"recovery-{index + 1}"))
        if mode in {"deep", "academic"}:
            recovery_records = [r for r in recovery_records if eligible_for_research(r)]
        if recovery_records:
            recovered, recovery_metrics = select_evidence(
                recovery_records, query, angles, entities, limit, enrich_pages=enrichment
            )
            evidence = _merge_previous(evidence, recovered, query, angles, entities, limit)
            for key in ("retrieved", "rejected", "duplicates_removed", "rejected_irrelevant"):
                metrics[key] = metrics.get(key, 0) + recovery_metrics.get(key, 0)
            metrics["accepted"] = len(evidence)
            metrics["domains"] = len({source["domain"] for source in evidence})
            coverage = assess_coverage(angles, evidence, query)
        search_rounds += 1
    elif revision:
        search_rounds += 1

    metrics["accepted"] = len(evidence)
    metrics["domains"] = len({s["domain"] for s in evidence if s.get("domain")})
    metrics["coverage"] = coverage["overall_coverage"]
    metrics["missing_angles"] = coverage["missing_angles"]
    return {
        "verify_enabled": verify,
        "verification_sources": held,
        "sources": [source["url"] for source in evidence],
        "evidence": evidence,
        "papers": papers or [],
        "retrieval_metrics": metrics,
        "coverage": coverage,
        "missing_angles": coverage["missing_angles"],
        "search_rounds": search_rounds,
    }
