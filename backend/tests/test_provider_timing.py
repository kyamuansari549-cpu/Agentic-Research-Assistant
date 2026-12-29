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
    assert usage.current.get().attempts[1]["result"] == "HTTP 503 (server)"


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
    assert helper.call_args.args[3] == llm.settings.gemini_helper_model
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


def test_nvidia_prototype_routes_research_only(monkeypatch, clock):
    from pydantic import SecretStr

    from app.tools import nvidia

    monkeypatch.setattr(llm.settings, "nvidia_research", True)
    monkeypatch.setattr(llm.settings, "nvidia_api_key", SecretStr("test-secret"))
    monkeypatch.setattr(llm, "_call_groq_once", Mock(return_value="default"))
    post = Mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "test report"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )
    )
    monkeypatch.setattr(httpx.Client, "post", post)
    for task in ("planner", "papers", "chart", "writer", "repair", "critic"):
        assert llm.call_llm("system", "sample", task=task) == "test report"
    assert llm.call_llm("system", "sample") == "default"
    assert post.call_count == 6
    payload = post.call_args.kwargs["json"]
    assert payload["model"] == nvidia.MODEL == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert not payload["chat_template_kwargs"]["enable_thinking"]
    tracker = usage.current.get()
    assert tracker.summary()["tokens"] == 90
    assert tracker.summary()["calls"] == 7  # 6 NVIDIA + 1 default Groq attempt
    assert "test-secret" not in str(tracker.attempts)


def test_nvidia_local_guard():
    from app.config import Settings

    with pytest.raises(ValueError, match="local prototypes"):
        Settings(nvidia_research=True, backend_url="https://example.org")
    with pytest.raises(ValueError, match="requires NVIDIA_API_KEY"):
        Settings(nvidia_research=True, nvidia_api_key="", backend_url="http://localhost:8000")


@pytest.mark.parametrize("task", ["verify", "critic"])
def test_review_exhausts_ready_providers_without_sleep(monkeypatch, clock, task):
    monkeypatch.setattr(llm, "_cloudflare_ready", lambda: True)
    groq = Mock(side_effect=llm._TransientLLMError("groq", "truncated response", category="truncated"))
    gemini = Mock(side_effect=llm._TransientLLMError("gemini", 503))
    monkeypatch.setattr(llm, "_call_groq_once", groq)
    monkeypatch.setattr(llm, "_call_gemini_once", gemini)
    with pytest.raises(RuntimeError, match="retry budget"):
        llm.call_llm("review", "draft", task=task, exclude_provider="cloudflare")
    assert groq.call_count == gemini.call_count == 1
    assert clock[0] == [0.0]


@pytest.mark.parametrize("task", sorted(llm.HELPER_TASKS | {"writer", "critic", "verify", "follow_up"}))
def test_cloud_first_for_every_stage(monkeypatch, clock, task):
    monkeypatch.setattr(llm, "_cloudflare_ready", lambda: True)
    monkeypatch.setattr(llm, "_call_cloudflare_once", Mock(return_value="cloud"))
    monkeypatch.setattr(llm, "_call_gemini_once", Mock(return_value="independent"))
    groq = Mock(return_value="last")
    monkeypatch.setattr(llm, "_call_groq_once", groq)
    assert llm.call_llm("a", "b", task=task) == "cloud"
    assert llm.call_llm("a", "b", task="verify", exclude_provider="cloudflare") == "independent"
    groq.assert_not_called()


def test_cloud_setup_skips_long_groq_cooldown(monkeypatch, clock):
    monkeypatch.setattr(llm, "_cloudflare_ready", lambda: True)
    monkeypatch.setattr(llm, "_fallback_ready", lambda: False)
    groq = Mock(side_effect=llm._TransientLLMError("groq", 429, 60))
    monkeypatch.setattr(llm, "_call_groq_once", groq)
    for _ in range(2):
        with pytest.raises(RuntimeError, match="retry budget"):
            llm.call_llm("a", "b", task="verify", exclude_provider="cloudflare")
    groq.assert_called_once()
    assert clock[0] == [0.0]


@pytest.mark.parametrize("gemini", [True, False])
def test_short_groq_cooldown_after_alternatives_exhausted(monkeypatch, clock, gemini):
    monkeypatch.setattr(llm, "_cloudflare_ready", lambda: True)
    monkeypatch.setattr(llm, "_fallback_ready", lambda: gemini)
    usage.current.get().available_at[f"groq:{llm.settings.groq_model}"] = 5
    fallback = Mock(side_effect=llm._TransientLLMError("gemini", 503))
    monkeypatch.setattr(llm, "_call_gemini_once", fallback)
    monkeypatch.setattr(llm, "_call_groq_once", Mock(return_value="ok"))
    assert llm.call_llm("a", "b", task="verify", exclude_provider="cloudflare") == "ok"
    assert fallback.call_count == int(gemini)
    assert clock[0] == [5.0]
