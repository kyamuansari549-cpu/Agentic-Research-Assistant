"""Per-job provider usage shared with LangGraph nodes and retrieval threads."""

from collections import Counter
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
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
    available_at: dict[str, float] = field(default_factory=dict)
    page_fetches: dict = field(default_factory=dict, repr=False)
    verified_quotes: dict[tuple, str] = field(default_factory=dict, repr=False)
    attempts: list[dict] = field(default_factory=list)

    def record_attempt(self, provider, result, seconds, model):
        with self.lock:
            self.attempts.append(
                {
                    "provider": provider,
                    "model": model,
                    "result": result,
                    "seconds": round(seconds, 2),
                }
            )

    job: dict | None = None

    def authorize(self, price):
        from app import db

        with db.get_conn() as conn:
            cur = conn.cursor()
            if not db.USE_POSTGRES:
                cur.execute("BEGIN IMMEDIATE")
            cur.execute(db.sql("SELECT reserved FROM research_jobs WHERE id=? AND owner=? AND state='running'"
                               + (" FOR UPDATE" if db.USE_POSTGRES else "")),
                        (self.job["id"], self.job["owner"]))
            row = cur.fetchone()
            if not row:
                raise BudgetReached("Research stopped or reassigned.")
            total = Decimal(row["reserved"]) + price
            if settings.max_run_usd is not None and total > Decimal(str(settings.max_run_usd)):
                raise BudgetReached("Research reached the configured spend ceiling.")
            if price:
                cur.execute(db.sql("UPDATE research_jobs SET reserved=? WHERE id=?"),
                            (str(total), self.job["id"]))
            return total

    reserved: Decimal = Decimal(0)

    def before_call(self, provider=None):
        """Reserve before dispatch, retaining charges for failed and concurrent attempts."""

        with self.lock:
            if self.counts["total"] >= settings.max_job_tokens:
                raise BudgetReached("Research reached the configured token budget.")

            if self.job and settings.max_run_usd is None:
                self.authorize(Decimal(0))
            if settings.max_run_usd is not None:
                price = settings.request_ceiling_usd.get(provider)
                if price is None or not 0 <= price < float("inf"):
                    raise BudgetReached(f"No valid request ceiling for {provider}.")
                amount = Decimal(str(price))
                next_total = self.authorize(amount) if self.job else self.reserved + amount
                if next_total > Decimal(str(settings.max_run_usd)):
                    raise BudgetReached("Research reached the configured spend ceiling.")
                self.reserved = next_total

    def retry(self, delay, *, is_retry=True):
        with self.lock:
            self.counts["retries"] += int(is_retry)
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
            priced = not self.incomplete and not self.counts["nvidia"] and not self.counts["cloudflare"]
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
                "backoff": round(self.counts["backoff"], 2),
                "calls": len(self.attempts) or (self.counts["groq"] + self.counts["gemini"] + self.counts["nvidia"] + self.counts["cloudflare"]),
                "tokens": self.counts["total"] if not self.incomplete else None,
                "reserved_usd": float(self.reserved) if settings.max_run_usd else None,
                "estimated_usd": round(cost, 6) if priced and self.counts["total"] else None,
            }
