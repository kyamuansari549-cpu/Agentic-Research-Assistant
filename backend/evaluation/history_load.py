"""Exercise read-only report history queries on a disposable local database."""

import json
import math
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from time import perf_counter
from urllib.parse import urlsplit

from app import db
from app.config import settings


def read(i):
    start = perf_counter()
    db.list_reports("local-load-test", search="trial" if i % 2 else "")
    return (perf_counter() - start) * 1000


def main():
    if not db.USE_POSTGRES or urlsplit(settings.database_url).hostname not in {
        "127.0.0.1",
        "localhost",
    }:
        raise SystemExit("Use a local PostgreSQL test database with an existing schema.")
    try:
        with ThreadPoolExecutor(12) as clients:
            times = sorted(clients.map(read, range(100)))
        print(
            json.dumps(
                dict(
                    reads=len(times),
                    clients=12,
                    pool_size=settings.db_pool_size,
                    median_ms=round(median(times), 2),
                    p95_ms=round(times[math.ceil(0.95 * len(times)) - 1], 2),
                    checked_out=db.pool.pool.checkedout(),
                )
            )
        )
    finally:
        db.pool.dispose()


if __name__ == "__main__":
    main()
