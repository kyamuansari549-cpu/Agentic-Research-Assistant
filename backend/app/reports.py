"""Account-scoped report operations."""

import json

from fastapi import APIRouter, Depends, HTTPException

from app import db
from app.auth import get_current_user
from app.rate_limit import limit_user
from app.schemas import FollowUpRequest, FollowUpResponse, LibraryEntry, ReportNotes
from app.tools.follow_up import answer_follow_up

router = APIRouter()


@router.get("/api/reports")
def get_reports(
    user: dict = Depends(get_current_user),
    before: str = "",
    search: str = "",
    starred: bool = False,
):
    if len(search) > 300 or len(before) > 100:
        raise HTTPException(422, "History filter too long")
    try:
        return db.list_reports(user["id"], before, search.strip(), starred)
    except ValueError:
        raise HTTPException(422, "Invalid history cursor") from None


@router.get("/api/reports/{report_id}")
def get_report(report_id: str, user: dict = Depends(get_current_user)):
    report = db.get_report(user["id"], report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


@router.post("/api/reports/{report_id}/follow-up", response_model=FollowUpResponse)
def report_follow_up(report_id: str, req: FollowUpRequest, user: dict = Depends(get_current_user)):
    """Answer a follow-up question grounded only in a saved report."""
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty")
    if len(req.question) > 2000:
        raise HTTPException(413, "Question too long")
    limit_user(user["id"], "follow-up", max_requests=30)
    report = db.get_report(user["id"], report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    evidence = list(report["metadata"].get("evidence") or [])
    if req.compare_id and req.compare_id != report_id:
        other = get_report(req.compare_id, user)
        next_id = max((int(s["id"][1:]) for s in evidence), default=0) + 1
        evidence = [dict(s, title="Current report · " + s.get("title", "")) for s in evidence]
        for i, source in enumerate(other["metadata"].get("evidence") or []):
            evidence.append(
                dict(
                    source,
                    id=f"S{next_id + i}",
                    title="Comparison report · " + source.get("title", ""),
                )
            )
    history = [turn.model_dump() for turn in req.history[-10:]]
    try:
        answer = answer_follow_up(
            report["report_markdown"],
            req.question,
            history,
            evidence,
        )
    except RuntimeError as exc:
        raise HTTPException(503, "Follow-up service unavailable") from exc
    return FollowUpResponse(answer=answer)


@router.put("/api/reports/{report_id}/notes")
def update_notes(report_id: str, req: ReportNotes, user: dict = Depends(get_current_user)):
    limit_user(user["id"], "notes", max_requests=60)
    report = db.get_report(user["id"], report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    metadata = report["metadata"]
    from app import report_cache
    previously_flagged = any(n["note"].endswith("] Flagged") for n in metadata.get("notes", []))
    metadata["notes"] = req.model_dump()["notes"]
    new_flag = not previously_flagged and any(n["note"].endswith("] Flagged") for n in metadata["notes"])
    with db.get_conn() as conn:
        cur = conn.cursor()
        cur.execute(db.sql("UPDATE reports SET metadata=? WHERE id=? AND user_id=?"),
                    (json.dumps(metadata), report_id, user["id"]))
        if not cur.rowcount:
            raise HTTPException(404, "Report not found")
        if new_flag and metadata.get("cache_version"):
            rule = report_cache.policy(report["query"], metadata["options"])
            if rule:
                with report_cache.optional(cur):
                    cur.execute(db.sql("""UPDATE report_cache SET flags=flags+1
                        WHERE cache_key=? AND generated=?"""), (rule[0], metadata["original_generated_at"]))
    return {"saved": True}


@router.delete("/api/reports/{report_id}")
def delete_report(report_id: str, user: dict = Depends(get_current_user)):
    deleted = db.delete_report(user["id"], report_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Report not found")
    return {"deleted": True}


@router.put("/api/reports/{report_id}/library")
def organise_report(report_id: str, req: LibraryEntry, user: dict = Depends(get_current_user)):
    limit_user(user["id"], "library", max_requests=60)
    with db.get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            db.sql("""UPDATE reports SET title=?, folder=?, tags=?, starred=?
                              WHERE id=? AND user_id=?"""),
            (
                req.title.strip(),
                req.folder.strip(),
                req.tags.strip(),
                int(req.starred),
                report_id,
                user["id"],
            ),
        )
        if not cur.rowcount:
            raise HTTPException(404, "Report not found")
    return {"saved": True}
