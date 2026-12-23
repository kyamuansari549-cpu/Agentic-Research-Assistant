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
    assert tracker.attempts[1] == {
        "provider": "gemini",
        "model": llm.settings.gemini_model,
        "seconds": 12,
        "result": "timeout",
    }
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


@pytest.mark.parametrize("task", ["planner", "papers", "chart", "repair"])
def test_helper_routing(task, clock, monkeypatch):
    helper = Mock(return_value="helper")
    monkeypatch.setattr(llm, "_call_gemini_once", helper)
    monkeypatch.setattr(llm, "_call_groq_once", Mock(return_value="primary"))
    assert llm.call_llm("a", "b", task=task) == "helper"
    assert helper.call_args.args[-1] == llm.settings.gemini_helper_model
    for main in ["writer", "critic"]:
        assert llm.call_llm("a", "b", task=main) == "primary"


def test_unavailable_helper(clock, monkeypatch):
    post = Mock(return_value=httpx.Response(404))
    monkeypatch.setattr(llm.httpx, "post", post)
    monkeypatch.setattr(llm, "_call_groq_once", Mock(return_value="primary"))
    for task in ["planner", "papers"]:
        assert llm.call_llm("a", "b", task=task) == "primary"
    post.assert_called_once()


def test_developer_sample():
    from evaluation.nvidia import MODEL, benchmark

    client = Mock()
    client.post.return_value = httpx.Response(
        200,
        json={
            "choices": [
                {"message": {"content": "Amber is shorter at 7 km versus 12 km. [S1] [S2]"}}
            ]
        },
    )
    result = benchmark(client, "fixture", MODEL)
    assert result["citation_checks_passed"]
    assert "fixture" not in str(result)
