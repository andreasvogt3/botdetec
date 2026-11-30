"""End-to-end Neon PostgreSQL verification script.

Creates tables from database/schema.sql, inserts a dummy bot record (via batch
insert), queries it back, verifies the fields, and cleans up the test row.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

# Allow running directly via `python3 scripts/test_db.py` from repo root.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database import DatabaseClient


def main() -> None:
    test_external_id = f"test-bot-{uuid.uuid4().hex[:12]}"
    dummy_record = {
        "external_id": test_external_id,
        "platform": "web",
        "username": "dummy_bot_account",
        "bot_score": 0.94,
        "is_bot": True,
        "confidence": 0.91,
        "detection_reason": "automated_smoke_test",
        "features": {
            "requests_per_min": 420,
            "headless_browser": True,
        },
    }

    with DatabaseClient() as db:
        print("1. Checking Neon database connectivity...")
        assert db.health_check(), "Database health check failed"
        print("   Connected successfully.")

        print("2. Applying database/schema.sql...")
        db.apply_schema()
        print("   Schema applied successfully.")

        try:
            print(f"3. Batch-inserting dummy bot record ({test_external_id})...")
            inserted = db.batch_insert_bot_records([dummy_record])
            assert len(inserted) == 1, f"Expected 1 inserted row, got {len(inserted)}"
            print(f"   Inserted row id={inserted[0]['id']}")

            print("4. Querying dummy bot record back...")
            fetched = db.get_bot_record_by_external_id(test_external_id)
            assert fetched is not None, "Failed to query inserted bot record"
            assert fetched["username"] == dummy_record["username"]
            assert fetched["is_bot"] is True
            assert abs(fetched["bot_score"] - dummy_record["bot_score"]) < 1e-6
            assert fetched["features"] == dummy_record["features"]
            print(
                f"   Verified row: id={fetched['id']}, external_id={fetched['external_id']}, "
                f"username={fetched['username']}, bot_score={fetched['bot_score']}, "
                f"is_bot={fetched['is_bot']}, features={fetched['features']}"
            )
        finally:
            print(f"5. Cleaning up test row ({test_external_id})...")
            deleted = db.delete_bot_record_by_external_id(test_external_id)
            remaining = db.get_bot_record_by_external_id(test_external_id)
            assert deleted == 1, f"Expected 1 deleted row, got {deleted}"
            assert remaining is None, "Test row still exists after cleanup"
            print(f"   Cleaned up {deleted} row(s) and verified removal.")

    print("PASS: Neon PostgreSQL schema, insert, query, and cleanup all succeeded.")


if __name__ == "__main__":
    main()
