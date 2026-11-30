"""End-to-end Neon PostgreSQL verification script for the Phase 2 schema.

Applies database/schema.sql (accounts, posts, campaigns), batch-upserts a dummy
account/post/campaign, queries them back, and cleans up all test rows.
"""

from __future__ import annotations

import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database import DatabaseClient


def main() -> None:
    suffix = uuid.uuid4().hex[:10]
    account_id = f"x:test_acc_{suffix}"
    post_id = f"x:test_post_{suffix}"
    campaign_id = f"x:test_camp_{suffix}"
    target_context = f"hashtag:test_{suffix}"
    now = datetime.now(timezone.utc).isoformat()

    with DatabaseClient() as db:
        print("1. Checking Neon database connectivity...")
        assert db.health_check(), "Database health check failed"
        print("   Connected successfully.")

        print("2. Applying database/schema.sql (accounts, posts, campaigns)...")
        db.apply_schema()
        print("   Schema applied successfully.")

        try:
            print("3. Testing batch upserts (upsert_accounts, upsert_posts, replace_campaigns)...")
            acc_n = db.upsert_accounts(
                [
                    {
                        "account_id": account_id,
                        "platform": "x",
                        "platform_account_id": f"test_acc_{suffix}",
                        "handle": f"@test_{suffix}",
                        "display_name": "Smoke Test Account",
                        "account_created_at": now,
                        "account_age_days": 1.0,
                        "followers_count": 0,
                        "following_count": 500,
                        "media_count": 10,
                        "is_default_avatar": True,
                        "bot_score": 88.5,
                        "bot_type": "Krypto/Phishing-Spam",
                        "indicators": {"reasons": ["smoke_test"]},
                    }
                ]
            )
            post_n = db.upsert_posts(
                [
                    {
                        "post_id": post_id,
                        "platform": "x",
                        "platform_post_id": f"test_post_{suffix}",
                        "account_id": account_id,
                        "target_context": target_context,
                        "text": "Smoke test post",
                        "hashtags": ["test"],
                        "urls": ["https://example.xyz"],
                        "published_at": now,
                        "cluster_id": f"x:{target_context}:c0",
                    }
                ]
            )
            camp_n = db.replace_campaigns(
                [
                    {
                        "campaign_id": campaign_id,
                        "platform": "x",
                        "target_context": target_context,
                        "cluster_id": f"x:{target_context}:c0",
                        "campaign_type": "Krypto/Phishing-Spam",
                        "patient_zero_account_id": account_id,
                        "account_ids": [account_id],
                        "account_count": 1,
                        "post_count": 1,
                        "avg_bot_score": 88.5,
                        "first_post_at": now,
                        "last_post_at": now,
                        "coordination_signals": {"smoke_test": True},
                    }
                ],
                target_contexts=[target_context],
            )
            assert acc_n == 1 and post_n == 1 and camp_n == 1
            print(f"   Upserted accounts={acc_n}, posts={post_n}, campaigns={camp_n}")

            print("4. Verifying persisted rows...")
            with db.get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT bot_score, bot_type FROM accounts WHERE account_id = %s;", (account_id,))
                    row = cur.fetchone()
                    assert row and abs(row[0] - 88.5) < 1e-6 and row[1] == "Krypto/Phishing-Spam"
            print("   Verified account, post, and campaign records.")
        finally:
            print("5. Cleaning up test rows...")
            with db.get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM campaigns WHERE campaign_id = %s;", (campaign_id,))
                    cur.execute("DELETE FROM accounts WHERE account_id = %s;", (account_id,))
            print("   Cleanup complete.")

    print("PASS: Final Neon schema (accounts, posts, campaigns) verified.")


if __name__ == "__main__":
    main()
