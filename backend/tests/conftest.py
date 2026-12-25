import os
import secrets

import pytest

# Never use production credentials, outbound services or the developer's report history.
os.environ.update(
    DATABASE_URL="sqlite:///test.db",
    JWT_SECRET=secrets.token_urlsafe(40),
    GROQ_API_KEY="",
    GOOGLE_API_KEY="",
    TAVILY_API_KEY="",
    RESEND_API_KEY="",
    GOOGLE_CLIENT_SECRET="",
    GOOGLE_CLIENT_ID="",
    BACKEND_URL="http://localhost:8000",
    FRONTEND_URL="http://localhost:5173",
    ALLOWED_ORIGINS="http://localhost:5173",
    JOB_WORKERS="1",
    MAX_REVISION_CYCLES="1",
    MAX_SUBTASKS="3",
)


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    from app import db, rate_limit
    from app.tools import link_check

    # No outbound citation requests for fixture URLs.
    monkeypatch.setattr(link_check, "probe", lambda url: "unchecked")

    rate_limit._reset()
    monkeypatch.setattr(db, "_DB_PATH", str(tmp_path / "test.db"))
    db.init_db()


@pytest.fixture
def user():
    from app import auth, db

    u = db.upsert_user("test", "tester@example.test", "Avery", "")
    return u, {"Authorization": "Bearer " + auth.create_access_token(u["id"])}


@pytest.fixture
def providers(monkeypatch):
    from unittest.mock import Mock

    from app.agents import coder, critic, planner, researcher, writer
    from app.tools import follow_up

    records = [
        dict(
            title="Solar cell measurements",
            href="https://example.test/study",
            body="The two measured panels converted 18% and 22% of incoming light.",
        )
    ]
    monkeypatch.setattr(planner, "call_llm", Mock(return_value='["How do the panels compare?"]'))
    monkeypatch.setattr(researcher, "_fetch_and_filter_papers", Mock(return_value=[]))
    monkeypatch.setattr(researcher, "_throttled_search", Mock(return_value=records))
    monkeypatch.setattr(coder, "call_llm", Mock(return_value="{}"))
    monkeypatch.setattr(
        writer,
        "call_llm",
        Mock(
            return_value=(
                "# Solar cell measurements\n\n## Findings\n\nThe measured panels converted 18% "
                "and 22% of incoming light. [S1]"
            )
        ),
    )
    monkeypatch.setattr(critic, "call_llm", Mock(return_value="VERDICT: APPROVE\nFEEDBACK: None"))
    monkeypatch.setattr(follow_up, "call_llm", Mock(return_value="The second panel reached 22% [S1]."))
    monkeypatch.setattr("app.tools.verification.call_llm", Mock(return_value='{"C1/S1":{"supported":true,"quote":"The two measured panels converted 18% and 22% of incoming light."}}'))
    return records
