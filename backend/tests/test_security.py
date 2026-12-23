"""Security regression tests: rate limiter, input guards, executor hardening."""

import pytest
from fastapi import HTTPException

from app.rate_limit import TokenBucket, check_rate_limit


def _reset():
    from app import rate_limit

    rate_limit._buckets.clear()


def test_rate_limiter_allows_then_blocks():
    _reset()
    for _ in range(5):
        check_rate_limit("test-key", max_requests=5, window_seconds=60)
    with pytest.raises(HTTPException) as exc:
        check_rate_limit("test-key", max_requests=5, window_seconds=60)
    assert exc.value.status_code == 429


def test_rate_limiter_window_resets():
    _reset()
    import time

    check_rate_limit("win-key", max_requests=1, window_seconds=1)
    with pytest.raises(HTTPException):
        check_rate_limit("win-key", max_requests=1, window_seconds=1)
    time.sleep(1.1)
    check_rate_limit("win-key", max_requests=1, window_seconds=1)  # no raise


def test_rate_limiter_is_per_key():
    _reset()
    check_rate_limit("a", max_requests=1, window_seconds=60)
    check_rate_limit("b", max_requests=1, window_seconds=60)  # different key: fine


def test_rate_limiter_429_has_retry_after():
    _reset()
    check_rate_limit("retry-key", max_requests=1, window_seconds=60)
    with pytest.raises(HTTPException) as exc:
        check_rate_limit("retry-key", max_requests=1, window_seconds=60)
    assert exc.value.status_code == 429
    retry_after = int(exc.value.headers["Retry-After"])
    assert 1 <= retry_after <= 60


def test_token_bucket_refills_gradually():
    now = [1000.0]
    bucket = TokenBucket(capacity=2, refill_rate=1.0, clock=lambda: now[0])
    assert bucket.allow()[0] is True
    assert bucket.allow()[0] is True
    allowed, retry_after = bucket.allow()
    assert allowed is False and retry_after == pytest.approx(1.0)
    now[0] += 0.5  # half a token: still not enough
    assert bucket.allow()[0] is False
    now[0] += 0.5  # one full token refilled
    assert bucket.allow()[0] is True


def test_input_length_guard():
    from app.main import MAX_QUERY_CHARS, MAX_TEXT_CHARS, _limit_text

    assert _limit_text("hello", MAX_TEXT_CHARS, "Text") == "hello"
    with pytest.raises(HTTPException) as exc:
        _limit_text("x" * (MAX_QUERY_CHARS + 1), MAX_QUERY_CHARS, "Query")
    assert exc.value.status_code == 413


def test_chart_rejects_code_and_oversized_inputs():
    from app.tools.charts import render_chart

    assert render_chart("print(2 + 2)", []) is None
    assert render_chart("x" * 10000, []) is None


def test_chart_rejects_unknown_fields_and_unverified_values():
    import json

    from app.tools.charts import render_chart

    points = [dict(label="West", source="S1", value=10), dict(label="East", source="S2", value=30)]
    chart = dict(title="Share", unit="%", points=points)
    evidence = [dict(id="S1", passage="West 10%"), dict(id="S2", passage="East 30%")]
    assert render_chart(json.dumps(dict(chart, code="print(2)")), evidence) is None
    assert render_chart(json.dumps(chart), evidence)[1].startswith("data:image/png;base64,")
    points[0]["value"] = 12
    assert render_chart(json.dumps(chart), evidence) is None


def test_security_headers_present():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.headers["X-Frame-Options"] == "DENY"
        assert "Referrer-Policy" in r.headers


def test_pypdf_import_migrated():
    """PyPDF2 (abandoned, infinite-loop CVE) replaced by maintained pypdf fork."""
    import app.tools.pdf_parser as pp

    assert pp.PdfReader.__module__.startswith("pypdf")
