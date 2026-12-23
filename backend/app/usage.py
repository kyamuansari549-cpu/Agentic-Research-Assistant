"""Per-job provider usage shared with LangGraph nodes and retrieval threads."""

from collections import Counter
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic

from app.config import settings

current = ContextVar("job_usage", default=None)


class BudgetReached(RuntimeError):
    pass


@dataclass
class Usage:
    started: float = field(default_factory=monotonic)
    counts: Counter = field(default_factory=Counter)
    lock: Lock = field(default_factory=Lock)
    incomplete: bool = False

    def before_call(self):
        with self.lock:
            if self.counts["total"] >= settings.max_job_tokens:
                raise BudgetReached("Research reached the configured token budget.")

    def retry(self, delay):
        with self.lock:
            self.counts["retries"] += 1
            self.counts["backoff"] += delay

    def record(self, provider, tokens_in, tokens_out):
        with self.lock:
            self.incomplete |= tokens_in is None or tokens_out is None
            self.counts[provider] += 1
            self.counts[provider + "_in"] += tokens_in or 0
            self.counts[provider + "_out"] += tokens_out or 0
            self.counts["total"] += (tokens_in or 0) + (tokens_out or 0)

    def summary(self):
        with self.lock:
            cost = 0
            priced = not self.incomplete
            for provider in ("groq", "gemini"):
                if self.counts[provider]:
                    for kind, suffix in (("input", "_in"), ("output", "_out")):
                        price = getattr(settings, provider + "_" + kind + "_per_million")
                        if price is None:
                            priced = False
                        else:
                            cost += self.counts[provider + suffix] * price / 1_000_000
            return {
                "seconds": round(monotonic() - self.started, 2),
                "retries": self.counts["retries"],
                "backoff": self.counts["backoff"],
                "calls": self.counts["groq"] + self.counts["gemini"],
                "tokens": self.counts["total"] if not self.incomplete else None,
                "estimated_usd": round(cost, 6) if priced and self.counts["total"] else None,
            }
