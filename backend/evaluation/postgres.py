"""Smoke test the disposable PostgreSQL service supplied by the CI job."""

import os

from app import db, jobs
from app.config import settings


def main():
    if os.environ.get("CI") != "true" or settings.database_url != (
        "postgresql://postgres:local-ci@127.0.0.1:5432/research_test"
    ):
        raise RuntimeError("Run only against the isolated CI service")
    db.init_db()
    db.init_db()
    user = db.upsert_user("fixture", "fixture@example.test", "Tester", "")
    jid = jobs.enqueue(user["id"], "Storage smoke test")
    claimed = jobs.claim()
    assert claimed["id"] == jid
    assert jobs.save(claimed, [], "done", {"final_report": "Example", "review_status": "approved"})
    row = jobs.read(jid, user["id"])
    assert row["state"] == "done"
    report = db.get_report(user["id"], row["report_id"])
    assert report["metadata"]["review_status"] == "approved"
    assert db.get_report("other", row["report_id"]) is None
    assert db.delete_report(user["id"], row["report_id"])
    print("PostgreSQL transition, ownership and report persistence checks passed.")


if __name__ == "__main__":
    main()
