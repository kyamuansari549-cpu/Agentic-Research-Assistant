"""Phase 2 semantic report cache — unit tests (offline, no network).

Plan: ~/workspace/proactivity/ara-semantic-cache-2026-12-25/phase2-semantic-cache-plan.md

These tests target the intended ``app.semantic_cache`` API:

    is_personal(question) -> bool
    is_time_relative(question) -> bool
    extract_numbers(question) -> iterable of numbers / numeric strings
    ttl_seconds(question) | ttl_hours | ttl_days | ttl_for | ttl_class
    cosine(a, b) -> float          (alias: cosine_similarity)
    SIMILARITY_THRESHOLD ~= 0.92   (optional constant)

Name resolution is deliberately tolerant (a few aliases per function, TTL in
seconds/hours/days or a class label) so the suite survives small naming
differences in the implementation. The *intent* is not tolerant:

- personal and time-relative questions never enter / hit the cache;
- a number/date mismatch blocks a hit even at cosine == 1.0;
- TTL classes order news/price (1d) < tech (7d) < science (30d)
  < history/definition (90d);
- true paraphrases clear the 0.92 threshold, near-misses do not.

Embedding calls are never made: fixture vectors are hand-built below.
If the module has not landed yet the whole file skips instead of erroring.
"""

import math

import pytest

semantic_cache = pytest.importorskip(
    "app.semantic_cache",
    reason="app.semantic_cache not implemented yet (Phase 2 in progress)",
)

THRESHOLD = 0.92


# --------------------------------------------------------------------------
# API resolution helpers
# --------------------------------------------------------------------------

def _fn(*names):
    for name in names:
        fn = getattr(semantic_cache, name, None)
        if callable(fn):
            return fn
    pytest.fail(
        f"app.semantic_cache exposes none of {names}; "
        "update the implementation or these tests to agree on names"
    )


def _optional_fn(*names):
    for name in names:
        fn = getattr(semantic_cache, name, None)
        if callable(fn):
            return fn
    return None


def is_personal(question):
    return bool(_fn("is_personal", "looks_personal", "is_personal_question")(question))


def is_time_relative(question):
    return bool(
        _fn("is_time_relative", "is_time_sensitive", "time_relative")(question)
    )


def extract_numbers(question):
    """Normalize whatever extract_numbers returns to a set of strings."""
    raw = _fn("extract_numbers", "numbers_in", "extract_numeric_tokens")(question)
    out = set()
    for value in raw or []:
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        out.add(str(value).replace(",", "").strip().rstrip("%"))
    return out


def cosine(a, b):
    return float(_fn("cosine", "cosine_similarity")(a, b))


_TTL_CLASS_DAYS = {
    "news": 1, "price": 1, "time_relative": 1, "daily": 1,
    "tech": 7, "technology": 7, "product": 7, "weekly": 7,
    "science": 30, "general": 30, "monthly": 30,
    "history": 90, "definition": 90, "evergreen": 90, "quarterly": 90,
}


def ttl_days(question):
    """Resolve the module's TTL API to days, whatever unit it uses."""
    for name, per_day in (
        ("ttl_seconds", 86400),
        ("ttl_hours", 24),
        ("ttl_days", 1),
        ("ttl_for", None),
        ("ttl_class", 86400),
        ("classify_ttl", None),
    ):
        fn = getattr(semantic_cache, name, None)
        if not callable(fn):
            continue
        value = fn(question)
        if isinstance(value, (tuple, list)):  # e.g. ("science", 2592000)
            value = value[-1] if isinstance(value[-1], (int, float)) else value[0]
        if isinstance(value, str):
            key = value.strip().lower().replace("-", "_").replace(" ", "_")
            if key in _TTL_CLASS_DAYS:
                return float(_TTL_CLASS_DAYS[key])
            pytest.fail(f"unknown TTL class label {value!r} for {question!r}")
        value = float(value)
        if per_day is not None:
            return value / per_day
        # ttl_for with unknown unit: infer from magnitude.
        if value > 100_000:
            return value / 86400
        if value > 500:
            return value / 24
        return value
    pytest.fail("app.semantic_cache exposes no TTL function "
                "(ttl_seconds/ttl_hours/ttl_days/ttl_for/ttl_class)")


def guards_allow(question):
    """A question may enter / hit the cache only if no guard rejects it."""
    combined = _optional_fn(
        "is_cacheable", "guards_pass", "eligible_for_cache", "should_cache"
    )
    if combined is not None:
        result = combined(question, question) if combined is semantic_cache.guards_pass else combined(question)
        if isinstance(result, (tuple, list)):  # (ok, reason)
            return bool(result[0])
        return bool(result)
    return not is_personal(question) and not is_time_relative(question)


def decide_hit(cached_q, cached_vec, new_q, new_vec):
    """Reference composition of the plan's read-path guards.

    Mirrors the plan: hit only if guards pass on the incoming question,
    numbers/dates match exactly, and cosine clears the threshold.
    """
    if not guards_allow(new_q):
        return False
    if extract_numbers(cached_q) != extract_numbers(new_q):
        return False
    return cosine(cached_vec, new_vec) >= THRESHOLD


# --------------------------------------------------------------------------
# Guards: personal questions
# --------------------------------------------------------------------------

@pytest.mark.parametrize("question", [
    "What should I study for my exam?",
    "Help me write my resume",
    "What is my CGPA if I scored 7.9 this semester?",
    "Plan a diet for me based on my weight",
])
def test_personal_questions_rejected(question):
    assert is_personal(question)
    assert not guards_allow(question)


@pytest.mark.parametrize("question", [
    "How does pollution affect the ozone layer?",
    "What is artificial intelligence?",
    "How does memory work in the human brain?",
    "Which crops grow best in vertical farms?",
])
def test_impersonal_questions_not_flagged_personal(question):
    assert not is_personal(question)


# --------------------------------------------------------------------------
# Guards: time-relative questions
# --------------------------------------------------------------------------

@pytest.mark.parametrize("question", [
    "latest iPhone price today",
    "What is the current weather in Lucknow?",
    "Today's news headlines",
    "What is the price of gold right now?",
])
def test_time_relative_questions_rejected(question):
    assert is_time_relative(question)
    assert not guards_allow(question)


@pytest.mark.parametrize("question", [
    "How does pollution affect the ozone layer?",
    "When did India gain independence?",
    "What is photosynthesis?",
])
def test_evergreen_questions_not_flagged_time_relative(question):
    assert not is_time_relative(question)


# --------------------------------------------------------------------------
# Guards: numbers / dates
# --------------------------------------------------------------------------

def test_extract_numbers_finds_years_and_quantities():
    numbers = extract_numbers("In 2024, 15% of 1,000 surveyed students used AI tools")
    assert "2024" in numbers
    assert "15" in numbers
    assert "1000" in numbers


def test_extract_numbers_empty_when_no_numbers():
    assert extract_numbers("How does pollution affect the ozone layer?") == set()


def test_year_mismatch_blocks_hit_even_at_identical_vectors():
    # Same embedding, different year: must never hit (plan guard).
    vec = [1.0, 0.0, 0.0]
    assert not decide_hit(
        "What was India's GDP growth in 2024?", vec,
        "What was India's GDP growth in 2025?", vec,
    )


def test_same_year_allows_hit():
    vec = [1.0, 0.0, 0.0]
    assert decide_hit(
        "What was India's GDP growth in 2024?", vec,
        "India GDP growth rate 2024", vec,
    )


def test_quantity_mismatch_blocks_hit():
    vec = [1.0, 0.0, 0.0]
    assert not decide_hit(
        "Is 100 grams of protein per day safe?", vec,
        "Is 200 grams of protein per day safe?", vec,
    )


# --------------------------------------------------------------------------
# TTL classifier: 1d news/price < 7d tech < 30d science < 90d history/def.
# --------------------------------------------------------------------------

TTL_CASES = [
    # (question, min_days, max_days)
    ("What is the price of gold?", 0.5, 2),
    ("Latest stock market news", 0.5, 2),
    ("How does the iPhone camera compare to the Pixel camera?", 5, 10),
    ("What explains the rise of smaller language models?", 5, 10),
    ("How does pollution affect the ozone layer?", 20, 45),
    ("What does research say about sleep and memory?", 20, 45),
    ("When did India gain independence?", 60, 120),
    ("What is photosynthesis?", 60, 120),
]


@pytest.mark.parametrize("question,min_days,max_days", TTL_CASES)
def test_ttl_class_ranges(question, min_days, max_days):
    days = ttl_days(question)
    assert min_days <= days <= max_days, f"{question!r} -> {days} days"


def test_ttl_ordering_news_tech_science_history():
    news = ttl_days("What is the price of gold?")
    tech = ttl_days("How does the iPhone camera compare to the Pixel camera?")
    science = ttl_days("How does pollution affect the ozone layer?")
    history = ttl_days("When did India gain independence?")
    assert news < tech < science < history


# --------------------------------------------------------------------------
# Cosine similarity
# --------------------------------------------------------------------------

def test_cosine_identical_vectors_is_one():
    assert cosine([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) == pytest.approx(1.0)


def test_cosine_orthogonal_vectors_is_zero():
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_cosine_opposite_vectors_is_minus_one():
    assert cosine([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)


def test_cosine_scale_invariant():
    assert cosine([2.0, 0.0], [5.0, 0.0]) == pytest.approx(1.0)


def test_cosine_zero_vector_does_not_crash_with_nan():
    try:
        result = cosine([0.0, 0.0], [1.0, 0.0])
    except ValueError:
        return  # raising is an acceptable contract
    assert result == 0.0
    assert not math.isnan(result)


def test_threshold_constant_matches_plan_if_exposed():
    for name in ("SIMILARITY_THRESHOLD", "THRESHOLD", "DEFAULT_THRESHOLD",
                 "SEMANTIC_THRESHOLD"):
        value = getattr(semantic_cache, name, None)
        if isinstance(value, (int, float)):
            assert 0.85 <= float(value) <= 0.98
            return
    pytest.skip("no threshold constant exposed; plan value 0.92 assumed")


# --------------------------------------------------------------------------
# Fixture pairs: paraphrases hit, near-misses miss.
#
# Vectors are hand-built stand-ins for embeddings (no network, no model):
# paraphrase pairs point nearly the same way (cosine > 0.92), near-miss
# pairs are deliberately separated below threshold. The number/personal/
# time guards above cover the cases where real embeddings score high
# despite different meaning (2024 vs 2025 at cosine 1.0 must still miss).
# --------------------------------------------------------------------------

PARAPHRASE_PAIRS = [
    # (cached question, cached vec, new question, new vec)
    (
        "How does pollution affect the ozone layer?", [1.0, 0.10, 0.0],
        "What is the impact of pollution on the ozone layer?", [1.0, 0.16, 0.02],
    ),
    (
        "What does research say about sleep and memory?", [0.0, 1.0, 0.10],
        "How does sleep affect memory according to research?", [0.03, 1.0, 0.18],
    ),
    (
        "Which crops grow best in vertical farms?", [0.2, 0.0, 1.0],
        "What crops are best suited for vertical farming?", [0.26, 0.02, 1.0],
    ),
]

NEAR_MISS_PAIRS = [
    # Capital vs economic capital: similar words, different answer.
    (
        "What is the capital of India?", [1.0, 0.0, 0.3],
        "What is the economic capital of India?", [0.55, 0.75, 0.3],
    ),
    # Cause vs effect of the same topic.
    (
        "What causes climate change?", [1.0, 0.2, 0.0],
        "What are the effects of climate change?", [0.6, 0.2, 0.75],
    ),
    # Same entity, different attribute.
    (
        "How tall is the Eiffel Tower?", [0.9, 0.1, 0.0],
        "When was the Eiffel Tower built?", [0.45, 0.1, 0.85],
    ),
]


@pytest.mark.parametrize("cached_q,cached_v,new_q,new_v", PARAPHRASE_PAIRS)
def test_paraphrase_pairs_hit(cached_q, cached_v, new_q, new_v):
    assert cosine(cached_v, new_v) >= THRESHOLD
    assert decide_hit(cached_q, cached_v, new_q, new_v)


@pytest.mark.parametrize("cached_q,cached_v,new_q,new_v", NEAR_MISS_PAIRS)
def test_near_miss_pairs_miss(cached_q, cached_v, new_q, new_v):
    assert cosine(cached_v, new_v) < THRESHOLD
    assert not decide_hit(cached_q, cached_v, new_q, new_v)


def test_personal_paraphrase_still_misses():
    # Even a perfect embedding match must not serve a cached report
    # to a personal question.
    vec = [1.0, 0.0, 0.0]
    assert not decide_hit(
        "How should students prepare for exams?", vec,
        "What should I study for my exam?", vec,
    )


def test_time_relative_paraphrase_still_misses():
    vec = [1.0, 0.0, 0.0]
    assert not decide_hit(
        "iPhone price in India", vec,
        "latest iPhone price today", vec,
    )


# --------------------------------------------------------------------------
# Embedding is mocked: guard rejection must not need the network.
# If the module exposes an embed function, ensure the guard helpers above
# work with it replaced by a fake that would explode if called.
# --------------------------------------------------------------------------

def test_guards_do_not_call_embedding(monkeypatch):
    embed = _optional_fn("embed_question", "embed_text", "embed", "get_embedding")
    if embed is None:
        pytest.skip("module exposes no embed function to mock")

    def explode(*args, **kwargs):
        raise AssertionError("embedding must not be called by guard checks")

    monkeypatch.setattr(semantic_cache, embed.__name__, explode)
    assert not guards_allow("What should I study for my exam?")
    assert not guards_allow("latest iPhone price today")
    assert guards_allow("How does pollution affect the ozone layer?")
