"""
Pydantic request/response models for the API layer.
"""
from pydantic import BaseModel, Field

# ── Original research pipeline ────────────────────────────────────────────────

class ResearchRequest(BaseModel):
    force_refresh: bool = False
    query: str
    mode: str = Field("deep", pattern="^(quick|deep|academic)$")
    scope: str = Field("all", pattern="^(all|web|papers)$")
    format: str = Field("report", pattern="^(report|brief|comparison)$")


class ResearchJobResponse(BaseModel):
    job_id: str


class FollowUpTurn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=20000)


class FollowUpRequest(BaseModel):
    compare_id: str | None = Field(None, max_length=64)
    question: str
    history: list[FollowUpTurn] = Field(default_factory=list, max_length=10)


class FollowUpResponse(BaseModel):
    answer: str


class ExtractTextResponse(BaseModel):
    text: str
    filename: str
    kind: str          # pdf | image
    char_count: int
    truncated: bool


class AgentEvent(BaseModel):
    """
    A single event emitted while the agent graph runs.
    Streamed to the frontend over Server-Sent Events (SSE) so the
    UI can render a live "agents at work" timeline.
    """
    job_id: str
    agent: str                 # planner | researcher | coder | critic | writer | system
    status: str                # started | completed | error
    message: str
    payload: dict | None = None


# ── Paraphrasing ──────────────────────────────────────────────────────────────

class ParaphraseRequest(BaseModel):
    text: str
    style: str = "academic"    # academic | casual | concise


class ParaphraseResponse(BaseModel):
    retained_sentences: list[int] = Field(default_factory=list)
    original: str
    paraphrased: str
    style: str


# ── Plagiarism check ──────────────────────────────────────────────────────────

class PlagiarismRequest(BaseModel):
    text: str


class SuspiciousSegment(BaseModel):
    segment: str
    reason: str
    sources: list[str] = []


class PlagiarismResponse(BaseModel):
    originality_score: int | None
    risk_level: str
    sentences_checked: int
    sentences_sampled: int
    suspicious_segments: list[SuspiciousSegment]
    overall_summary: str
    disclaimer: str


# ── AI content detection ──────────────────────────────────────────────────────

class AIDetectRequest(BaseModel):
    text: str


class AISignal(BaseModel):
    signal: str
    example: str


class AIDetectResponse(BaseModel):
    style_score: int | None
    signals_found: list[AISignal]
    overall_summary: str
    disclaimer: str


# ── PDF upload / chat ─────────────────────────────────────────────────────────

class PDFUploadResponse(BaseModel):
    session_id: str
    filename: str
    page_count: int
    char_count: int
    preview: str               # first ~300 chars of extracted text


class PDFChatRequest(BaseModel):
    session_id: str
    question: str


class PDFChatResponse(BaseModel):
    session_id: str
    question: str
    answer: str
    pages: list[int]
    partial: bool


# ── Summarization ─────────────────────────────────────────────────────────────

class SummarizeRequest(BaseModel):
    text: str
    mode: str = "brief"        # brief | detailed


class SummarizeResponse(BaseModel):
    summary: str
    mode: str
    original_length: int       # character count of input
    summary_length: int        # character count of summary


# ── Research gap finder ───────────────────────────────────────────────────────

class ResearchGapRequest(BaseModel):
    text: str


class ResearchGap(BaseModel):
    basis: str
    quote: str
    title: str
    description: str
    type: str


class ResearchGapResponse(BaseModel):
    gaps: list[ResearchGap]
    limitations_noted_by_authors: str
    suggested_future_directions: list[str]
    overall_assessment: str


class ReportNote(BaseModel):
    start: int = Field(ge=0)
    quote: str = Field(min_length=1, max_length=500)
    note: str = Field(max_length=1000)


class ReportNotes(BaseModel):
    notes: list[ReportNote] = Field(max_length=40)


class LibraryEntry(BaseModel):
    title: str = Field("", max_length=140)
    folder: str = Field("", max_length=60)
    tags: str = Field("", max_length=200)
    starred: bool = False
