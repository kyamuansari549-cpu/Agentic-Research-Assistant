"""Cloudflare, Groq and Gemini and per-report provider cooldowns."""

import math
import time
from email.utils import parsedate_to_datetime

import httpx
from groq import APIConnectionError, APIStatusError, APITimeoutError, Groq

from app.config import settings
from app.tools import nvidia
from app.usage import current

_groq_client = (
    Groq(api_key=settings.groq_api_key, timeout=30.0, max_retries=0)
    if settings.groq_api_key
    else None
)

GEMINI_URL_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)

_TRANSIENT_CODES = (429, 500, 502, 503, 504, 529)
_RETRY_DELAYS = (2, 5, 10, 20, 30)
_GEMINI_TIMEOUT = httpx.Timeout(12.0, connect=4.0)
_RETRY_WINDOW = 100.0


def _retry_after(headers):
    raw = headers.get("retry-after")
    if not raw:
        return 0.0
    try:
        seconds = float(raw)
    except ValueError:
        try:
            seconds = parsedate_to_datetime(raw).timestamp() - time.time()
        except (ValueError, TypeError, OverflowError, OSError):
            return 0.0
    return max(0.0, seconds) if math.isfinite(seconds) else 0.0


class _TransientLLMError(Exception):
    def __init__(self, provider, code, retry_after=0.0, category=None):
        self.provider = provider
        self.code = code
        self.retry_after = retry_after
        self.category = category or (
            "rate_limit" if code == 429 else
            "auth" if code in (401, 403) else
            "bad_request" if code == 400 else
            "not_found" if code == 404 else
            "server" if isinstance(code, int) and code >= 500 else
            str(code)
        )
        self.result = f"HTTP {code} ({self.category})" if isinstance(code, int) else code
        super().__init__(f"{provider} {self.result}")


HELPER_TASKS = {"planner", "papers", "chart", "repair"}
TASK_OUTPUT_CAPS = {
    "planner": 1200, "papers": 300, "chart": 1200, "repair": 1800,
    "verify": 4096, "writer": 6000, "critic": 1800, "follow_up": 1800, "default": 3000,
}


def _call_groq_once(system_prompt: str, user_prompt: str, temperature: float, max_tokens=3000, *, verify=False) -> str:
    """Single Groq attempt. 429/5xx -> _TransientLLMError (eligible for
    Gemini failover); anything else (bad key, bad request) raises as-is."""
    try:
        response = _groq_client.chat.completions.create(
            model=settings.groq_model,
            **({"extra_body": {"reasoning_effort": "low"}}
               if settings.groq_model.startswith("openai/gpt-oss-")
               and verify else {}),
            temperature=temperature,
            max_tokens=max_tokens,
            tool_choice="none",  # force plain text (no tool-calling)
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        if tracker := current.get():
            tracker.record(
                "groq",
                getattr(response.usage, "prompt_tokens", None),
                getattr(response.usage, "completion_tokens", None),
            )
        choice = response.choices[0]
        content = choice.message.content
        if not isinstance(content, str) or not content.strip():
            raise _TransientLLMError("groq", "empty response", category="empty")
        if getattr(choice, "finish_reason", None) == "length":
            raise _TransientLLMError("groq", "truncated response", category="truncated")
        return content.strip()
    except APITimeoutError as exc:
        raise _TransientLLMError("groq", "timeout") from exc
    except APIConnectionError as exc:
        raise _TransientLLMError("groq", "connection error") from exc
    except APIStatusError as exc:
        # RateLimitError (429) is a subclass of APIStatusError, so this
        # covers both 429 and 5xx (overload / internal errors). Anything
        # else (401 bad key, 400 bad request, 404 retired model) is
        # non-transient: fail fast so the real cause surfaces.
        if exc.status_code in _TRANSIENT_CODES or exc.status_code == 413:
            raise _TransientLLMError(
                "groq", exc.status_code, _retry_after(exc.response.headers)
            ) from exc
        raise RuntimeError(f"Groq request failed (HTTP {exc.status_code}).") from exc


def _call_gemini_once(system_prompt: str, user_prompt: str, temperature: float, model=None, max_tokens=3000) -> str:
    """Single Gemini attempt via generateContent REST. 429/503 -> transient."""
    url = GEMINI_URL_TEMPLATE.format(model=model or settings.gemini_model)
    headers = {"x-goog-api-key": settings.google_api_key}
    body = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
    }
    try:
        resp = httpx.post(url, headers=headers, json=body, timeout=_GEMINI_TIMEOUT)
    except httpx.TimeoutException as exc:
        raise _TransientLLMError("gemini", "timeout") from exc
    except httpx.TransportError as exc:
        raise _TransientLLMError("gemini", "connection error") from exc
    if resp.status_code in _TRANSIENT_CODES:
        raise _TransientLLMError("gemini", resp.status_code, _retry_after(resp.headers))
    if resp.status_code != 200:
        raise _TransientLLMError("gemini", resp.status_code)
    try:
        data = resp.json()
        if tracker := current.get():
            meta = data.get("usageMetadata", {})
            inputs = meta.get("promptTokenCount")
            total = meta.get("totalTokenCount")
            tracker.record("gemini", inputs, total - inputs if total and inputs else None)
        candidate = data["candidates"][0]
        if candidate.get("finishReason") == "MAX_TOKENS":
            raise _TransientLLMError("gemini", "truncated response", category="truncated")
        parts = candidate["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        if not text.strip():
            raise ValueError("Empty response")
    except (KeyError, IndexError, ValueError, TypeError, AttributeError) as exc:
        raise _TransientLLMError("gemini", "invalid response") from exc
    return text.strip()


def _fallback_ready() -> bool:
    # Gemini is a primary provider when Groq is absent, even if fallback
    # routing is disabled.
    return bool(
        settings.google_api_key
        and (settings.llm_fallback_enabled or _groq_client is None)
    )


def _prototype_research(system_prompt, user_prompt, temperature, task):
    tracker = current.get()
    if tracker:
        tracker.before_call("nvidia")
    started = time.monotonic()
    result = "failed"
    try:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        with httpx.Client(timeout=60.0) as client:
            answer, usage = nvidia.complete(
                client,
                settings.nvidia_api_key.get_secret_value().strip(),
                nvidia.MODEL,
                messages,
                temperature,
                4096 if task == "writer" else 2048,
            )
        if tracker:
            tracker.record("nvidia", usage.get("prompt_tokens"), usage.get("completion_tokens"))
        result = "ok"
        return answer
    except httpx.TimeoutException:
        result = "timeout"
        raise RuntimeError("NVIDIA request timed out.") from None
    except (httpx.HTTPError, KeyError, ValueError, IndexError, TypeError, AttributeError):
        raise RuntimeError("NVIDIA request failed or returned an invalid response.") from None
    finally:
        if tracker:
            tracker.record_attempt("nvidia", result, time.monotonic() - started, nvidia.MODEL)


def _cloudflare_ready() -> bool:
    return bool(
        settings.cloudflare_account_id.strip()
        and settings.cloudflare_api_token.strip()
    )


def _call_cloudflare_once(system_prompt, user_prompt, temperature, max_tokens):
    url = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{settings.cloudflare_account_id.strip()}/ai/v1/chat/completions"
    )
    try:
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {settings.cloudflare_api_token.strip()}"},
            json={
                "model": settings.cloudflare_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
            timeout=httpx.Timeout(60.0, connect=5.0),
        )
    except httpx.TimeoutException as exc:
        raise _TransientLLMError("cloudflare", "timeout") from exc
    except httpx.TransportError as exc:
        raise _TransientLLMError("cloudflare", "connection error") from exc
    if resp.status_code != 200:
        raise _TransientLLMError(
            "cloudflare", resp.status_code, _retry_after(resp.headers)
        )
    try:
        data = resp.json()
        answer = data["choices"][0]["message"]["content"].strip()
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise _TransientLLMError("cloudflare", "invalid response") from exc
    if not answer:
        raise _TransientLLMError("cloudflare", "empty response")
    tracker = current.get()
    if tracker:
        usage = data.get("usage") or {}
        tracker.record("cloudflare", usage.get("prompt_tokens"), usage.get("completion_tokens"))
    if data["choices"][0].get("finish_reason") in ("length", "max_tokens"):
        raise _TransientLLMError("cloudflare", "truncated response", category="truncated")
    return answer


def call_llm(
    system_prompt: str, user_prompt: str, temperature: float = 0.3, *, task="default", exclude_provider=""
) -> str:
    if settings.nvidia_research and task in {
        "planner",
        "papers",
        "chart",
        "writer",
        "repair",
        "critic",
    }:
        return _prototype_research(system_prompt, user_prompt, temperature, task)
    helper = settings.gemini_helper_model.strip()
    # Helper model only for small tasks. Writer/critic/follow-up always use
    # the main Gemini model when Gemini is selected or used as fallback.
    gemini_model = (helper if task in HELPER_TASKS and helper else settings.gemini_model)
    # Keep Cloudflare first for all tasks. Independent review still excludes
    # the writer. Preserve standalone installations' fallback order.
    cloud_ready = _cloudflare_ready()
    providers = []
    if cloud_ready:
        providers.append("cloudflare")
    if _groq_client is not None:
        providers.append("groq")
    if _fallback_ready():
        if cloud_ready:
            providers.insert(1, "gemini")
        elif helper and task in HELPER_TASKS:
            providers.insert(0, "gemini")
        else:
            providers.append("gemini")
    if exclude_provider:
        providers = [p for p in providers if p != exclude_provider]
    if not providers:
        raise RuntimeError(
            "No LLM provider is configured. Configure Cloudflare credentials, GROQ_API_KEY or GOOGLE_API_KEY "
            "in backend/.env."
        )
    tracker = current.get()
    # Each report has its own Usage, including the paper relevance worker.
    available = tracker.available_at if tracker else {}
    deadline = time.monotonic() + _RETRY_WINDOW
    last_exc = None
    for attempt in range(len(_RETRY_DELAYS) + 1):
        if not providers:
            break
        now = time.monotonic()
        # The task default wins ties. A slow fallback may already have consumed Groq's wait.
        def cooldown_key(name):
            model = {
                "groq": settings.groq_model,
                "gemini": gemini_model,
                "cloudflare": settings.cloudflare_model,
            }[name]
            return f"{name}:{model}"

        provider = min(
            providers, key=lambda name: max(now, available.get(cooldown_key(name), 0))
        )
        wait = max(0, available.get(cooldown_key(provider), 0) - now)
        # min() picks a ready provider first. Only wait for a short remaining
        # Groq cooldown when no alternative is ready. Never bypass Retry-After.
        last_resort = cloud_ready and provider == "groq" and 0 < wait <= 10
        if cloud_ready and provider == "groq" and wait and not last_resort:
            break
        if task in {"verify", "critic"}:
            if wait and not last_resort:
                break
            providers.remove(provider)
        if now + wait >= deadline:
            break
        if tracker and (attempt or wait):
            tracker.retry(wait, is_retry=bool(attempt))
        if wait:
            time.sleep(wait)
        if tracker:
            tracker.before_call(provider)
        started = time.monotonic()
        result = "failed"
        try:
            cap = TASK_OUTPUT_CAPS.get(task, 3000)
            if provider == "groq":
                answer = _call_groq_once(
                    system_prompt, user_prompt, temperature, cap,
                    **({"verify": True} if task == "verify" else {}),
                )
            elif provider == "gemini":
                answer = _call_gemini_once(
                    system_prompt, user_prompt, temperature, gemini_model, cap
                )
            else:
                answer = _call_cloudflare_once(
                    system_prompt, user_prompt, temperature, cap
                )
            result = "ok"
            return answer
        except _TransientLLMError as exc:
            last_exc = exc
            result = exc.result
            delay = _RETRY_DELAYS[min(attempt, len(_RETRY_DELAYS) - 1)]
            if provider == "gemini" and exc.code != 429:
                # Avoid spending another full fallback timeout in later stages.
                delay = 120
            if cloud_ready and provider == "groq" and exc.code == 429:
                if provider in providers:
                    providers.remove(provider)
                delay = max(delay, 0 if exc.retry_after else 60)
            available[cooldown_key(provider)] = time.monotonic() + max(delay, exc.retry_after)
        finally:
            seconds = time.monotonic() - started
            if tracker:
                model = {
                    "groq": settings.groq_model,
                    "gemini": gemini_model,
                    "cloudflare": settings.cloudflare_model,
                }[provider]
                tracker.record_attempt(provider, result, seconds, model)
            print(f"[llm] {provider} {result} after {seconds:.2f}s", flush=True)

    raise RuntimeError("No model provider available within the retry budget.") from last_exc
