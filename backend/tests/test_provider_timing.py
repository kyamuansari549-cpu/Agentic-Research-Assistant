"""Exercise failure timing without network requests or real sleeps."""

from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from app import usage
from app.tools import llm


@pytest.fixture
def clock(monkeypatch):
    now = [0.0]

    def advance(seconds):
        now[0] += seconds

    monkeypatch.setattr(llm, "time", SimpleNamespace(monotonic=lambda: now[0], sleep=advance))
    monkeypatch.setattr(llm, "_groq_client", object())
    monkeypatch.setattr(llm, "_fallback_ready", lambda: True)
    token = usage.current.set(usage.Usage())
    try:
        yield now, advance
    finally:
        usage.current.reset(token)


def test_repeated_429_and_slow_gemini(monkeypatch, clock):
    now, advance = clock
    busy = llm._TransientLLMError("groq", 429, 5)
    primary = Mock(side_effect=[busy, "ok", busy, "ok", busy, "ok"])

    def timeout(*args, **kwargs):
        advance(kwargs["timeout"].read)
        raise httpx.ReadTimeout("sensitive detail")

    fallback = Mock(side_effect=timeout)
    monkeypatch.setattr(llm, "_call_groq_once", primary)
    monkeypatch.setattr(llm.httpx, "post", fallback)
    for _ in range(3):
        assert llm.call_llm("test", "test") == "ok"
    fallback.assert_called_once()
    assert now[0] == 22
    tracker = usage.current.get()
    assert tracker.summary()["backoff"] == 10
    assert tracker.summary()["retries"] == 4
    assert tracker.attempts[1] == {"provider": "gemini", "seconds": 12, "result": "timeout"}
    assert "sensitive detail" not in str(tracker.attempts)
    advance(121)
    primary.side_effect = [busy]
    monkeypatch.setattr(llm, "_call_gemini_once", lambda *args: "recovered")
    assert llm.call_llm("test", "test") == "recovered"


def test_provider_retry_after_and_http_status(monkeypatch, clock):
    now, _ = clock
    primary = Mock(side_effect=[llm._TransientLLMError("groq", 429, 9), "ok"])
    monkeypatch.setattr(llm, "_call_groq_once", primary)
    monkeypatch.setattr(llm.httpx, "post", Mock(return_value=httpx.Response(503)))
    assert llm.call_llm("test", "test") == "ok"
    assert now[0] == 9
    assert usage.current.get().attempts[1]["result"] == "HTTP 503"


def test_long_retry_after_never_retries_early(monkeypatch, clock):
    monkeypatch.setattr(llm, "_fallback_ready", lambda: False)
    primary = Mock(side_effect=llm._TransientLLMError("groq", 429, 300))
    monkeypatch.setattr(llm, "_call_groq_once", primary)
    with pytest.raises(RuntimeError, match="retry budget"):
        llm.call_llm("test", "test")
    primary.assert_called_once()
    assert llm._retry_after(httpx.Headers({"Retry-After": "300"})) == 300
    assert llm._retry_after({"retry-after": "invalid"}) == 0
