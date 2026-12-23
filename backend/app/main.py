"""
FastAPI entrypoint.

Core endpoints:
  POST /api/research                  -> kicks off a research job, returns job_id
  GET  /api/research/{id}/stream      -> SSE stream of live agent activity

New tools endpoints:
  POST /api/paraphrase                -> rewrite text in academic/casual/concise style
  POST /api/plagiarism-check          -> AI-heuristic plagiarism analysis
  POST /api/ai-detect                 -> AI-content probability scoring
  POST /api/pdf-upload                -> upload a PDF, returns session_id + preview
  POST /api/pdf-chat                  -> ask a question about an uploaded PDF
  POST /api/summarize                 -> summarize text (brief or detailed)
  POST /api/research-gaps             -> identify research gaps in a paper/text
"""
import asyncio
import json
import os
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from sse_starlette.sse import EventSourceResponse
from starlette.middleware.sessions import SessionMiddleware

from app.schemas import (
    ResearchRequest, ResearchJobResponse,
    FollowUpRequest, FollowUpResponse, ExtractTextResponse,
    ParaphraseRequest, ParaphraseResponse,
    PlagiarismRequest, PlagiarismResponse,
    AIDetectRequest, AIDetectResponse,
    PDFUploadResponse, PDFChatRequest, PDFChatResponse,
    SummarizeRequest, SummarizeResponse,
    ResearchGapRequest, ResearchGapResponse,
    ResearchGap, SuspiciousSegment, AISignal,
)
from app.graph import research_graph
from app.config import settings
from app.rate_limit import limit_user
from app import db
from app.auth import (
    router as auth_router,
    get_current_user,
    get_current_user_from_query_or_header,
)
from app.tools.paraphraser import paraphrase
from app.tools.plagiarism_checker import check_plagiarism
from app.tools.ai_detector import detect_ai_content
from app.tools.pdf_parser import parse_pdf, store_pdf_session, get_pdf_session, delete_pdf_session
from app.tools.gap_finder import find_research_gaps, chat_with_pdf
from app.tools.summarizer import summarize
from app.tools.follow_up import answer_follow_up
from app.tools.extract import IMAGE_TYPES, extract_pdf_text, extract_image_text

db.init_db()

# Interactive API docs expose the full endpoint map to anyone, so they are
# off by default. Set ENABLE_API_DOCS=true locally when you need them.
_docs_enabled = os.getenv("ENABLE_API_DOCS", "").lower() == "true"
app = FastAPI(
    title="Agentic Research Assistant",
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)

# Required by Authlib to store the OAuth `state` between the /auth/login
# redirect and Google calling back to /auth/callback.
app.add_middleware(SessionMiddleware, secret_key=settings.jwt_secret)

# ALLOWED_ORIGINS env var: comma-separated list, e.g.
# "http://localhost:5173,https://your-frontend.vercel.app"
# Falls back to localhost only, so local dev keeps working unset.
_default_origins = "http://localhost:5173"
allowed_origins = [
    o.strip()
    for o in settings.allowed_origins.split(",")
    if o.strip()
]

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
    return response


# ── Input size guards ─────────────────────────────────────────────────────────
# Text tools call paid metered APIs (LLM, Tavily). Without caps, one huge
# request can burn quota or exhaust memory. 413, not silent truncation, so
# the caller knows exactly what happened.
MAX_QUERY_CHARS = 500       # research question
MAX_TEXT_CHARS = 20000      # paraphrase / summarize / plagiarism / ai-detect / gaps
MAX_QUESTION_CHARS = 2000   # pdf-chat question


def _limit_text(value: str, max_chars: int, field: str) -> str:
    if len(value) > max_chars:
        raise HTTPException(
            status_code=413,
            detail=f"{field} too long: {len(value)} chars (max {max_chars}).",
        )
    return value

# ── Self-ping: keeps Render free-tier from spinning down ──────────────────────
# Render shuts down a free service after 15 min of inactivity.
# This background task pings our own /api/health every 10 minutes so the
# server is always considered active and never goes to sleep.

async def _self_ping_loop():
    """Ping own health endpoint every 10 min to prevent Render spin-down."""
    import httpx
    ping_url = f"{settings.backend_url}/api/health"
    await asyncio.sleep(30)          # wait for server to finish starting
    while True:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.get(ping_url)
            print("[keep-alive] self-ping OK", flush=True)
        except Exception as exc:
            print(f"[keep-alive] self-ping failed: {exc}", flush=True)
        await asyncio.sleep(10 * 60)  # 10 minutes


@app.on_event("startup")
async def start_keep_alive():
    """Launch the self-ping loop as a background task on startup."""
    # Only run on Render (or any non-local environment).
    # Skip in local dev so we don't spam the terminal.
    if settings.backend_url.startswith("https://"):
        asyncio.create_task(_self_ping_loop())
        print("[keep-alive] background ping started", flush=True)


@app.on_event("startup")
async def warn_default_jwt_secret():
    """Loud warning if the JWT signing secret was never configured.

    The default is public (it's in the repo), so anyone could forge tokens.
    Render env has JWT_SECRET set -- this fires only for misconfigured deploys.
    """
    if settings.jwt_secret == "dev-secret-change-me":
        print(
            "[security] WARNING: using default JWT secret -- set JWT_SECRET env var!",
            flush=True,
        )

app.include_router(auth_router)

# In-memory job store -- fine for a portfolio/demo project.
# A production version would use Redis so jobs survive a server restart.
# (job_id -> {"query": str, "user_id": str})
_jobs: dict[str, dict] = {}

NODE_MESSAGES = {
    "planner": "Breaking your question into sub-tasks",
    "researcher": "Searching the web and summarizing findings",
    "coder": "Deciding whether a data analysis or chart is needed",
    "writer": "Drafting the report",
    "critic": "Reviewing the draft for gaps and unsupported claims",
    "finalize": "Finalizing the report",
}


@app.post("/api/research", response_model=ResearchJobResponse)
def start_research(req: ResearchRequest, user: dict = Depends(get_current_user)):
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty")
    _limit_text(req.query, MAX_QUERY_CHARS, "Query")
    # Research is the most expensive endpoint (LLM + search APIs per job).
    limit_user(user["id"], "research", max_requests=10)
    job_id = uuid.uuid4().hex[:12]
    _jobs[job_id] = {"query": req.query, "user_id": user["id"]}
    return ResearchJobResponse(job_id=job_id)


@app.get("/api/research/{job_id}/stream")
async def stream_research(
    job_id: str, user: dict = Depends(get_current_user_from_query_or_header)
):
    job = _jobs.get(job_id)
    if not job or job["user_id"] != user["id"]:
        raise HTTPException(status_code=404, detail="Unknown job_id")

    query = job["query"]

    # Per-node ceiling: if any single node (an LLM call, a search, etc.)
    # stalls past this, we abort with a visible error instead of leaving
    # the SSE connection open with no events and no exception -- that
    # silent-hang state is what previously showed a clean terminal log
    # while the frontend sat on "Waiting for the agent team to finish...".
    NODE_TIMEOUT_SECONDS = 150

    async def event_generator():
        initial_state = {"job_id": job_id, "query": query}
        revision_seen = set()

        try:
            agen = research_graph.astream(initial_state).__aiter__()
            while True:
                try:
                    step = await asyncio.wait_for(
                        agen.__anext__(), timeout=NODE_TIMEOUT_SECONDS
                    )
                except StopAsyncIteration:
                    break
                for node_name, node_output in step.items():
                    message = NODE_MESSAGES.get(node_name, f"{node_name} finished")
                    payload = None

                    # Flag when the critic sends work back for revision
                    if node_name == "critic" and not node_output.get("approved"):
                        count = node_output.get("revision_count", 0)
                        if count not in revision_seen:
                            revision_seen.add(count)
                            message = (
                                f"Requested a revision (round {count}): "
                                f"{node_output.get('critic_feedback', '')}"
                            )

                    if node_name == "coder":
                        message = (
                            "Wrote and ran a Python analysis script"
                            if node_output.get("code_used")
                            else "Decided no data analysis was needed"
                        )
                        payload = {
                            "code_used": node_output.get("code_used", False),
                            "code_output": node_output.get("code_output"),
                            "chart_path": node_output.get("chart_path"),
                        }

                    yield {
                        "event": "agent_step",
                        "data": json.dumps(
                            {
                                "agent": node_name,
                                "status": "completed",
                                "message": message,
                                "payload": payload,
                            }
                        ),
                    }

                    if node_name == "finalize":
                        report_text = node_output.get("final_report", "")
                        report_id = db.save_report(
                            user_id=user["id"],
                            query=query,
                            report_markdown=report_text,
                            chart_path=node_output.get("chart_path"),
                        )
                        yield {
                            "event": "final_report",
                            "data": json.dumps(
                                {"report": report_text, "report_id": report_id}
                            ),
                        }
        except asyncio.TimeoutError:
            yield {
                "event": "agent_step",
                "data": json.dumps(
                    {
                        "agent": "system",
                        "status": "error",
                        "message": (
                            f"A step took longer than {NODE_TIMEOUT_SECONDS}s "
                            "(likely a stalled LLM or search API call) and was "
                            "aborted."
                        ),
                    }
                ),
            }
        except Exception as exc:  # noqa: BLE001
            yield {
                "event": "agent_step",
                "data": json.dumps(
                    {"agent": "system", "status": "error", "message": str(exc)}
                ),
            }
        finally:
            _jobs.pop(job_id, None)

    return EventSourceResponse(event_generator())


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
def report_follow_up(
    report_id: str, req: FollowUpRequest, user: dict = Depends(get_current_user)
):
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


@app.delete("/api/reports/{report_id}")
def delete_report(report_id: str, user: dict = Depends(get_current_user)):
    deleted = db.delete_report(user["id"], report_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Report not found")
    return {"deleted": True}


@app.get("/api/health")
def health():
    return {"status": "ok"}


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
    """Heuristic plagiarism analysis using the LLM."""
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
        originality_score=result.get("originality_score"),
        risk_level=result.get("risk_level", "Unknown"),
        suspicious_segments=segments,
        overall_summary=result.get("overall_summary", ""),
        disclaimer=result.get("disclaimer", ""),
    )


# ─────────────────────────────────────────────────────────────────────────────
# AI content detection
# ─────────────────────────────────────────────────────────────────────────────

@app.post("/api/ai-detect", response_model=AIDetectResponse)
def ai_detect(req: AIDetectRequest, user: dict = Depends(get_current_user)):
    """Score how likely the text was AI-generated."""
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
        ai_probability=result.get("ai_probability"),
        verdict=result.get("verdict", "Unknown"),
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
    contents = await file.read()
    cap = 20 * 1024 * 1024 if is_pdf else 10 * 1024 * 1024
    if len(contents) > cap:
        raise HTTPException(
            status_code=413,
            detail=f"File must be smaller than {cap // (1024 * 1024)} MB.",
        )
    try:
        text = (
            extract_pdf_text(contents, filename)
            if is_pdf
            else extract_image_text(contents, image_mime)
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

    contents = await file.read()
    if len(contents) > 20 * 1024 * 1024:  # 20 MB hard cap
        raise HTTPException(status_code=413, detail="PDF must be smaller than 20 MB.")

    try:
        text = parse_pdf(contents, file.filename)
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
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    return PDFChatResponse(
        session_id=req.session_id,
        question=req.question,
        answer=answer,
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
