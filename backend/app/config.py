"""
Central configuration, loaded from environment variables / .env file.
"""
import secrets

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    nvidia_api_key: SecretStr = SecretStr("")
    nvidia_research: bool = False
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    tavily_api_key: str = ""  # optional -- used as fallback if DDG search fails
    semanticscholar_api_key: str = ""  # optional -- raises S2 rate limits (free key)
    unpaywall_email: str = ""  # optional -- enables legal OA PDF lookup; skipped if unset
    enable_paper_relevance_filter: bool = True  # LLM gate for off-topic papers; disable for ~3-5s faster jobs
    # --- LLM fallback (Groq primary -> Gemini on 429) ---
    # Same Google AI Studio key as embeddings (DocQA); NOT the OAuth client id/secret.
    google_api_key: str = ""  # optional -- enables Gemini fallback when Groq rate-limits
    gemini_model: str = "gemini-3.6-flash"  # override with GEMINI_MODEL if Google retires it again
    gemini_helper_model: str = "gemini-3.5-flash-lite"
    cloudflare_account_id: str = ""  # optional -- Workers AI primary provider
    cloudflare_api_token: str = ""
    cloudflare_model: str = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    llm_fallback_enabled: bool = True  # set false to keep legacy Groq-only long backoff
    max_revision_cycles: int = Field(1, ge=0, le=4)
    max_subtasks: int = Field(3, ge=1, le=5)

    # --- Auth (Google OAuth + JWT) ---
    google_client_id: str = ""
    google_client_secret: str = ""
    jwt_secret: str = ""
    jwt_expire_minutes: int = 60 * 24 * 7  # 7 days
    frontend_url: str = "http://localhost:5173"  # where we redirect after login
    backend_url: str = "http://localhost:8000"  # our own base URL, for the OAuth redirect_uri

    # --- Database (Supabase Postgres) ---
    database_url: str = "sqlite:///data.db"
    report_cache_enabled: bool = False
    report_cache_coalescing: bool = False
    # Phase 2 semantic cache: similar-question reuse. Shadow mode logs
    # would-hits and always serves fresh; turn shadow off only after the
    # logs show a near-zero wrong-hit rate.
    report_cache_semantic: bool = False
    report_cache_semantic_shadow: bool = True
    report_cache_semantic_threshold: float = Field(0.92, ge=0.0, le=1.0)
    report_cache_embedding_model: str = "@cf/baai/bge-small-en-v1.5"
    # Bump for incompatible report or evidence changes. Previous exact entries
    # and semantic shadow data become ineligible without deleting their rows.
    report_cache_version: str = Field("v5", min_length=1)
    report_cache_max_entries: int = Field(5000, ge=1)
    report_cache_public_questions: dict[str, int] = Field(default_factory=lambda: {
        "How are sodium-ion batteries changing electric vehicles?": 72,
        "What does research say about sleep and memory?": 168,
        "How do cities keep streets cool during heat waves?": 720,
        "How does reading on paper affect comprehension?": 720,
        "Which crops grow best in vertical farms?": 168,
        "What explains the rise of smaller language models?": 72,
        "How does music affect concentration while studying?": 168,
        "What makes a building energy efficient?": 720,
    })
    db_pool_size: int = Field(5, ge=1, le=50)
    shared_state: bool = False
    max_run_usd: float | None = Field(None, gt=0, allow_inf_nan=False)
    # Upper bounds per attempted request, including hidden tokens and provider fees.
    request_ceiling_usd: dict[str, float] = Field(default_factory=dict)
    job_workers: int = Field(2, ge=1, le=4)
    max_job_tokens: int = Field(60000, ge=1000)
    groq_input_per_million: float | None = Field(None, ge=0)
    groq_output_per_million: float | None = Field(None, ge=0)
    gemini_input_per_million: float | None = Field(None, ge=0)
    gemini_output_per_million: float | None = Field(None, ge=0)
    enable_api_docs: bool = False

    @model_validator(mode="after")
    def validate_deployment(self):
        if self.nvidia_research:
            from urllib.parse import urlsplit

            if urlsplit(self.backend_url).hostname not in {"localhost", "127.0.0.1", "::1"}:
                raise ValueError("NVIDIA research mode is for local prototypes only.")
            if not self.nvidia_api_key.get_secret_value().strip():
                raise ValueError("NVIDIA research mode requires NVIDIA_API_KEY.")
        if len(self.jwt_secret.strip()) < 32:
            if self.backend_url.startswith("https://") or self.jwt_secret:
                raise ValueError("Set JWT_SECRET to a random value with at least 32 characters.")
            self.jwt_secret = secrets.token_urlsafe(48)
        if self.backend_url.startswith("https://") and not self.database_url.startswith("postgresql://"):
            raise ValueError("Hosted deployments require a PostgreSQL DATABASE_URL.")
        return self

    # --- CORS ---
    # Comma-separated list of allowed frontend origins, e.g.:
    # "http://localhost:5173,http://localhost:5174,https://your-app.vercel.app"
    allowed_origins: str = "http://localhost:5173"
    # Optional -- if unset, the welcome email is silently skipped (see
    # app/tools/email.py) instead of breaking login.
    resend_api_key: str = ""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


settings = Settings()
