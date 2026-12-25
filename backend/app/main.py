"""Research jobs, saved reports and document tools."""

import asyncio
import json
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from starlette.middleware.sessions import SessionMiddleware

from app import db, jobs
from app.auth import get_current_user
from app.auth import router as auth_router
from app.config import settings
from app.rate_limit import limit_user
from app.schemas import (
    AIDetectRequest,
    AIDetectResponse,
    AISignal,
    ExtractTextResponse,
    FollowUpRequest,
    FollowUpResponse,
    ParaphraseRequest,
    ParaphraseResponse,
    PDFChatRequest,
    PDFChatResponse,
    PDFUploadResponse,
    PlagiarismRequest,
    PlagiarismResponse,
    ReportNotes,
    ResearchGap,
    ResearchGapRequest,
    ResearchGapResponse,
    ResearchJobResponse,
    ResearchRequest,
    SummarizeRequest,
    SummarizeResponse,
    SuspiciousSegment,
)
from app.tools.ai_detector import detect_ai_content
from app.tools.extract import IMAGE_TYPES, extract_image_text, extract_pdf_text
from app.tools.follow_up import answer_follow_up
from app.tools.gap_finder import chat_with_pdf, find_research_gaps
from app.tools.paraphraser import paraphrase
from app.tools.pdf_parser import delete_pdf_session, get_pdf_session, parse_pdf, store_pdf_session
from app.tools.plagiarism_checker import check_plagiarism
from app.tools.summarizer import summarize


@asynccontextmanager
async def lifespan(app):
    await asyncio.to_thread(db.init_db)
    workers = [asyncio.create_task(jobs.worker()) for _ in range(settings.job_workers)]
    try:
        yield
    finally:
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)


_docs_enabled = settings.enable_api_docs
app = FastAPI(
    lifespan=lifespan,
    title="Agentic Research Assistant",
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)

# Required by Authlib to store the OAuth `state` between the /auth/login
# redirect and Google calling back to /auth/callback.
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.jwt_secret,
    https_only=settings.backend_url.startswith("https://"),
)

# ALLOWED_ORIGINS env var: comma-separated list, e.g.
# "http://localhost:5173,https://your-frontend.vercel.app"
# Falls back to localhost only, so local dev keeps working unset.
allowed_origins = [o.strip() for o in settings.allowed_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _security_headers(request, call_next):
    """Baseline hardening headers for every API response."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"
    return response


# ── Input size guards ─────────────────────────────────────────────────────────
# Text tools call paid metered APIs (LLM, Tavily). Without caps, one huge
# request can burn quota or exhaust memory. 413, not silent truncation, so
# the caller knows exactly what happened.
MAX_QUERY_CHARS = 500  # research question
MAX_TEXT_CHARS = 20000  # paraphrase / summarize / plagiarism / ai-detect / gaps
MAX_QUESTION_CHARS = 2000  # pdf-chat question


def _limit_text(value: str, max_chars: int, field: str) -> str:
    if len(value) > max_chars:
        raise HTTPException(
            status_code=413,
            detail=f"{field} too long: {len(value)} chars (max {max_chars}).",
        )
    return value


app.include_router(auth_router)


@app.post("/api/research", response_model=ResearchJobResponse)
def start_research(req: ResearchRequest, user: dict = Depends(get_current_user)):
    if not req.query.strip():
        raise HTTPException(400, "Query cannot be empty")
    _limit_text(req.query, MAX_QUERY_CHARS, "Query")
    limit_user(user["id"], "research", max_requests=10)
    if req.force_refresh:
        limit_user(user["id"], "research-refresh", max_requests=3)
    options = req.model_dump(exclude={"query", "force_refresh"})
    return ResearchJobResponse(job_id=jobs.enqueue(
        user["id"], req.query.strip(), options, force_refresh=req.force_refresh
    ))


@app.get("/api/research/{job_id}/stream")
async def stream_research(job_id: str, user: dict = Depends(get_current_user)):
    row = await asyncio.to_thread(jobs.read, job_id, user["id"])
    if not row:
        raise HTTPException(404, "Unknown or expired job")

    async def stream():
        async for message in jobs.events(job_id, user["id"], row):
            if message is None:
                yield ": heartbeat\n\n"
            else:
                yield f"event: {message['event']}\ndata: {message['data']}\n\n"

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


@app.delete("/api/research/{job_id}")
def cancel_research(job_id: str, user: dict = Depends(get_current_user)):
    return {"cancelled": jobs.cancel(job_id, user["id"])}


@app.get("/api/reports")
def get_reports(user: dict = Depends(get_current_user)):
    return db.list_reports(user["id"])


@app.get("/api/reports/{report_id}")
def get_report(report_id: str, user: dict = Depends(get_current_user)):
    report = db.get_report(user["id"], report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


@app.post("/api/reports/{report_id}/follow-up", response_model=FollowUpResponse)
def report_follow_up(report_id: str, req: FollowUpRequest, user: dict = Depends(get_current_user)):
    """Answer a follow-up question grounded only in a saved report."""
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty")
    _limit_text(req.question, MAX_QUESTION_CHARS, "Question")
    limit_user(user["id"], "follow-up", max_requests=30)
    report = db.get_report(user["id"], report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    history = [turn.model_dump() for turn in req.history[-10:]]
    try:
        answer = answer_follow_up(report["report_markdown"], req.question, history)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return FollowUpResponse(answer=answer)


@app.put("/api/reports/{report_id}/notes")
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


@app.delete("/api/reports/{report_id}")
def delete_report(report_id: str, user: dict = Depends(get_current_user)):
    deleted = db.delete_report(user["id"], report_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Report not found")
    return {"deleted": True}


@app.get("/api/health")
def health():
    # Also check the database: a paused Supabase project used to leave
    # this endpoint green while login was broken. Still HTTP 200 either
    # way so Render's health check doesn't restart-loop the service
    # over a DB outage; monitors should read the "database" field.
    db_ok = db.ping_db()
    return {
        "status": "ok" if db_ok else "degraded",
        "database": "ok" if db_ok else "unreachable",
        "revision": os.getenv("RENDER_GIT_COMMIT", "")[:12] or None,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Paraphrasing
# ─────────────────────────────────────────────────────────────────────────────


@app.post("/api/paraphrase", response_model=ParaphraseResponse)
def paraphrase_text(req: ParaphraseRequest, user: dict = Depends(get_current_user)):
    """Rewrite text in the requested style (academic | casual | concise)."""
    _limit_text(req.text, MAX_TEXT_CHARS, "Text")
    limit_user(user["id"], "paraphrase", max_requests=60)
    valid_styles = {"academic", "casual", "concise"}
    style = req.style.lower() if req.style else "academic"
    if style not in valid_styles:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid style '{style}'. Choose from: {', '.join(valid_styles)}",
        )
    try:
        result = paraphrase(req.text, style)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return ParaphraseResponse(original=req.text, paraphrased=result, style=style)


# ─────────────────────────────────────────────────────────────────────────────
# Plagiarism check
# ─────────────────────────────────────────────────────────────────────────────


@app.post("/api/plagiarism-check", response_model=PlagiarismResponse)
def plagiarism_check(req: PlagiarismRequest, user: dict = Depends(get_current_user)):
    """Check sampled sentences against search results."""
    _limit_text(req.text, MAX_TEXT_CHARS, "Text")
    limit_user(user["id"], "plagiarism", max_requests=30)
    try:
        result = check_plagiarism(req.text)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    segments = [
        SuspiciousSegment(
            segment=s.get("segment", ""),
            reason=s.get("reason", ""),
            sources=s.get("sources", []),
        )
        for s in result.get("suspicious_segments", [])
        if isinstance(s, dict)
    ]

    return PlagiarismResponse(
        sentences_checked=result["sentences_checked"],
        sentences_sampled=result["sentences_sampled"],
        originality_score=result.get("originality_score"),
        risk_level=result.get("risk_level", "Unknown"),
        suspicious_segments=segments,
        overall_summary=result.get("overall_summary", ""),
        disclaimer=result.get("disclaimer", ""),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Writing style analysis
# ─────────────────────────────────────────────────────────────────────────────


@app.post("/api/ai-detect", response_model=AIDetectResponse)
def ai_detect(req: AIDetectRequest, user: dict = Depends(get_current_user)):
    """Describe English writing patterns."""
    _limit_text(req.text, MAX_TEXT_CHARS, "Text")
    limit_user(user["id"], "ai-detect", max_requests=60)
    try:
        result = detect_ai_content(req.text)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    signals = [
        AISignal(
            signal=s.get("signal", ""),
            example=s.get("example", "N/A"),
        )
        for s in result.get("signals_found", [])
        if isinstance(s, dict)
    ]

    return AIDetectResponse(
        style_score=result["style_score"],
        signals_found=signals,
        overall_summary=result.get("overall_summary", ""),
        disclaimer=result.get("disclaimer", ""),
    )


# ─────────────────────────────────────────────────────────────────────────────
# File -> text extraction (shared by all text tools)
# ─────────────────────────────────────────────────────────────────────────────


@app.post("/api/extract-text", response_model=ExtractTextResponse)
async def extract_text(
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
):
    """Extract text from a PDF or image so any text tool can use it."""
    limit_user(user["id"], "extract-text", max_requests=20)
    filename = file.filename or ""
    lower = filename.lower()
    is_pdf = lower.endswith(".pdf")
    image_mime = next((m for ext, m in IMAGE_TYPES.items() if lower.endswith(ext)), None)
    if not is_pdf and not image_mime:
        raise HTTPException(
            status_code=400,
            detail="Only PDF, PNG, JPG or WebP files are supported.",
        )
    cap = 20 * 1024 * 1024 if is_pdf else 10 * 1024 * 1024
    contents = await file.read(cap + 1)
    if len(contents) > cap:
        raise HTTPException(
            status_code=413,
            detail=f"File must be smaller than {cap // (1024 * 1024)} MB.",
        )
    try:
        text = (
            await asyncio.to_thread(extract_pdf_text, contents, filename)
            if is_pdf
            else await asyncio.to_thread(extract_image_text, contents, image_mime)
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"Could not extract text: {e}")
    truncated = len(text) > MAX_TEXT_CHARS
    return ExtractTextResponse(
        text=text[:MAX_TEXT_CHARS],
        filename=filename,
        kind="pdf" if is_pdf else "image",
        char_count=min(len(text), MAX_TEXT_CHARS),
        truncated=truncated,
    )


# ─────────────────────────────────────────────────────────────────────────────
# PDF upload + chat
# ─────────────────────────────────────────────────────────────────────────────


@app.post("/api/pdf-upload", response_model=PDFUploadResponse)
async def pdf_upload(
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
):
    """
    Upload a PDF, extract its text, and return a session_id for follow-up
    chat questions.  The file must be a valid PDF (content-type check is
    advisory; text extraction failure is the real guard).
    """
    limit_user(user["id"], "pdf-upload", max_requests=20)
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    contents = await file.read(20 * 1024 * 1024 + 1)
    if len(contents) > 20 * 1024 * 1024:  # 20 MB hard cap
        raise HTTPException(status_code=413, detail="PDF must be smaller than 20 MB.")

    try:
        text = await asyncio.to_thread(parse_pdf, contents, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Failed to parse PDF: {e}")

    # Count pages from "--- Page N ---" markers inserted by the parser
    page_count = text.count("--- Page ")
    session_id = store_pdf_session(file.filename, text, user["id"])
    preview = text[:300].replace("\n", " ").strip()

    return PDFUploadResponse(
        session_id=session_id,
        filename=file.filename,
        page_count=page_count,
        char_count=len(text),
        preview=preview,
    )


@app.post("/api/pdf-chat", response_model=PDFChatResponse)
def pdf_chat(req: PDFChatRequest, user: dict = Depends(get_current_user)):
    """Ask a question about a previously uploaded PDF."""
    _limit_text(req.question, MAX_QUESTION_CHARS, "Question")
    limit_user(user["id"], "pdf-chat", max_requests=30)
    session = get_pdf_session(req.session_id, user["id"])
    if not session:
        raise HTTPException(
            status_code=404,
            detail="PDF session not found or expired. Please re-upload the file.",
        )
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    try:
        answer = chat_with_pdf(session["text"], req.question)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    return PDFChatResponse(
        session_id=req.session_id,
        question=req.question,
        **answer,
    )


@app.delete("/api/pdf-session/{session_id}")
def pdf_session_delete(session_id: str, user: dict = Depends(get_current_user)):
    """Delete an uploaded PDF's session, freeing server memory immediately."""
    session = get_pdf_session(session_id, user["id"])
    if not session:
        raise HTTPException(status_code=404, detail="PDF session not found.")
    delete_pdf_session(session_id)
    return {"deleted": True}


# ─────────────────────────────────────────────────────────────────────────────
# Summarization
# ─────────────────────────────────────────────────────────────────────────────


@app.post("/api/summarize", response_model=SummarizeResponse)
def summarize_text(req: SummarizeRequest, user: dict = Depends(get_current_user)):
    """Summarize text in brief (3-5 sentences) or detailed (structured) mode."""
    _limit_text(req.text, MAX_TEXT_CHARS, "Text")
    limit_user(user["id"], "summarize", max_requests=60)
    mode = req.mode.lower() if req.mode else "brief"
    if mode not in {"brief", "detailed"}:
        raise HTTPException(
            status_code=400,
            detail="Invalid mode. Choose 'brief' or 'detailed'.",
        )
    try:
        result = summarize(req.text, mode)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    return SummarizeResponse(
        summary=result,
        mode=mode,
        original_length=len(req.text),
        summary_length=len(result),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Research gap finder
# ─────────────────────────────────────────────────────────────────────────────


@app.post("/api/research-gaps", response_model=ResearchGapResponse)
def research_gaps(req: ResearchGapRequest, user: dict = Depends(get_current_user)):
    """Identify research gaps, limitations, and future directions in a paper."""
    _limit_text(req.text, MAX_TEXT_CHARS, "Text")
    limit_user(user["id"], "research-gaps", max_requests=30)
    try:
        result = find_research_gaps(req.text)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    gaps = [
        ResearchGap(
            basis=g["basis"], quote=g["quote"],
            title=g.get("title", ""),
            description=g.get("description", ""),
            type=g.get("type", ""),
        )
        for g in result.get("gaps", [])
        if isinstance(g, dict)
    ]

    return ResearchGapResponse(
        gaps=gaps,
        limitations_noted_by_authors=result.get("limitations_noted_by_authors", ""),
        suggested_future_directions=result.get("suggested_future_directions", []),
        overall_assessment=result.get("overall_assessment", ""),
    )
