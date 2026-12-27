"""Idempotent PostgreSQL-to-PostgreSQL migration script for botdetec (e.g. Neon -> Aiven).

Streams all five schema tables in foreign-key order (``accounts``, ``posts``,
``campaigns``, ``watchlist``, ``account_labels``) using batched ``execute_values``
inserts with ``ON CONFLICT DO NOTHING``.

Safe to run even after the target database (Aiven) has already started collecting
fresh data: newer rows on the target are preserved and historical rows from the
source (Neon) are merged without duplicates.

Usage:
    python3 scripts/migrate_db.py --source "$NEON_URL" --target "$AIVEN_URL"
    python3 scripts/migrate_db.py --source "$NEON_URL" --target "$AIVEN_URL" --dry-run
    SOURCE_DATABASE_URL="$NEON_URL" DATABASE_URL="$AIVEN_URL" python3 scripts/migrate_db.py
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

import psycopg2
from psycopg2.extras import Json, execute_values

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.env import load_project_env
from database.db_client import DEFAULT_SCHEMA_PATH, _ensure_sslmode


@dataclass(frozen=True)
class TableSpec:
    """Column and conflict metadata for copying a single PostgreSQL table."""

    name: str
    columns: tuple[str, ...]
    jsonb_columns: frozenset[str]
    conflict_clause: str = "ON CONFLICT DO NOTHING"


TABLE_SPECS: tuple[TableSpec, ...] = (
    TableSpec(
        name="accounts",
        columns=(
            "account_id",
            "platform",
            "platform_account_id",
            "handle",
            "display_name",
            "account_created_at",
            "account_age_days",
            "followers_count",
            "following_count",
            "media_count",
            "hidden_subscribers",
            "is_default_avatar",
            "bot_score",
            "bot_type",
            "indicators",
            "profile_metadata",
            "first_seen_at",
            "last_seen_at",
            "updated_at",
        ),
        jsonb_columns=frozenset({"indicators", "profile_metadata"}),
    ),
    TableSpec(
        name="posts",
        columns=(
            "post_id",
            "platform",
            "platform_post_id",
            "account_id",
            "target_context",
            "parent_post_id",
            "is_reply",
            "text",
            "lang",
            "hashtags",
            "urls",
            "published_at",
            "like_count",
            "cluster_id",
            "nlp_metrics",
            "behavior_metrics",
            "raw_metadata",
            "created_at",
            "updated_at",
        ),
        jsonb_columns=frozenset(
            {"hashtags", "urls", "nlp_metrics", "behavior_metrics", "raw_metadata"}
        ),
    ),
    TableSpec(
        name="campaigns",
        columns=(
            "campaign_id",
            "platform",
            "target_context",
            "cluster_id",
            "campaign_type",
            "patient_zero_account_id",
            "account_ids",
            "account_count",
            "post_count",
            "avg_bot_score",
            "first_post_at",
            "last_post_at",
            "coordination_signals",
            "created_at",
            "updated_at",
        ),
        jsonb_columns=frozenset({"account_ids", "coordination_signals"}),
    ),
    TableSpec(
        name="watchlist",
        columns=(
            "platform",
            "target_value",
            "display_label",
            "config",
            "is_active",
            "last_scanned_at",
            "created_at",
        ),
        jsonb_columns=frozenset({"config"}),
        conflict_clause="ON CONFLICT (target_value) DO NOTHING",
    ),
    TableSpec(
        name="account_labels",
        columns=(
            "account_id",
            "platform",
            "label",
            "notes",
            "labeled_at",
        ),
        jsonb_columns=frozenset(),
        conflict_clause="ON CONFLICT (account_id) DO NOTHING",
    ),
)

TABLE_SPECS_BY_NAME: dict[str, TableSpec] = {spec.name: spec for spec in TABLE_SPECS}


def mask_db_url(url: str) -> str:
    """Mask password credentials in a PostgreSQL connection URL for safe logging."""
    parsed = urlparse(url)
    if parsed.password is None:
        return url
    host = parsed.hostname or ""
    port_part = f":{parsed.port}" if parsed.port else ""
    user_part = f"{parsed.username}:***@" if parsed.username else "***@"
    return urlunparse(parsed._replace(netloc=f"{user_part}{host}{port_part}"))


def _normalize_row(row: Sequence[Any], spec: TableSpec) -> tuple[Any, ...]:
    """Wrap JSONB fields in ``psycopg2.extras.Json`` while preserving SQL NULLs."""
    return tuple(
        Json(val) if (col in spec.jsonb_columns and val is not None) else val
        for col, val in zip(spec.columns, row, strict=True)
    )


def _count_rows(conn: Any, table_name: str) -> int:
    """Return exact row count for a known schema table."""
    if table_name not in TABLE_SPECS_BY_NAME:
        raise ValueError(f"Unknown table: {table_name}")
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {table_name};")
        row = cur.fetchone()
        return int(row[0]) if row else 0


def _table_exists(conn: Any, table_name: str) -> bool:
    """Return True if ``table_name`` exists in the connected PostgreSQL public schema."""
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s);", (f"public.{table_name}",))
        row = cur.fetchone()
        return bool(row and row[0])


def _select_specs(selected_tables: Iterable[str] | None) -> list[TableSpec]:
    """Resolve requested table names while preserving foreign-key copy order."""
    if not selected_tables:
        return list(TABLE_SPECS)
    wanted = {name.strip().lower() for name in selected_tables if name.strip()}
    unknown = sorted(wanted - set(TABLE_SPECS_BY_NAME))
    if unknown:
        raise ValueError(
            f"Unknown table(s): {', '.join(unknown)}. Valid: {', '.join(TABLE_SPECS_BY_NAME)}"
        )
    return [spec for spec in TABLE_SPECS if spec.name in wanted]


def copy_table(
    src_conn: Any,
    dst_conn: Any,
    spec: TableSpec,
    *,
    batch_size: int = 500,
    dry_run: bool = False,
) -> dict[str, int]:
    """Stream rows from ``src_conn`` into ``dst_conn`` for a single table."""
    source_rows = _count_rows(src_conn, spec.name)
    target_before = _count_rows(dst_conn, spec.name) if _table_exists(dst_conn, spec.name) else 0
    if dry_run or source_rows == 0:
        return {
            "source_rows": source_rows,
            "target_before": target_before,
            "transferred_batches": 0,
            "inserted": 0,
            "skipped": 0,
            "target_after": target_before,
        }

    cols_sql = ", ".join(spec.columns)
    select_sql = f"SELECT {cols_sql} FROM {spec.name};"
    insert_sql = f"INSERT INTO {spec.name} ({cols_sql}) VALUES %s {spec.conflict_clause};"

    batches = 0
    with src_conn.cursor() as src_cur, dst_conn.cursor() as dst_cur:
        src_cur.execute(select_sql)
        while True:
            rows = src_cur.fetchmany(batch_size)
            if not rows:
                break
            payload = [_normalize_row(row, spec) for row in rows]
            execute_values(dst_cur, insert_sql, payload, page_size=batch_size)
            batches += 1
    dst_conn.commit()

    target_after = _count_rows(dst_conn, spec.name)
    inserted = max(0, target_after - target_before)
    skipped = max(0, source_rows - inserted)
    return {
        "source_rows": source_rows,
        "target_before": target_before,
        "transferred_batches": batches,
        "inserted": inserted,
        "skipped": skipped,
        "target_after": target_after,
    }


def migrate_database(
    source_url: str,
    target_url: str,
    *,
    batch_size: int = 500,
    apply_schema: bool = True,
    dry_run: bool = False,
    tables: Sequence[str] | None = None,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
) -> dict[str, dict[str, int]]:
    """Copy all botdetec tables from ``source_url`` to ``target_url`` idempotently."""
    src_dsn = _ensure_sslmode(source_url.strip())
    dst_dsn = _ensure_sslmode(target_url.strip())
    if src_dsn == dst_dsn:
        raise ValueError("Source and target DATABASE_URL must not be identical.")
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1.")

    specs = _select_specs(tables)
    summary: dict[str, dict[str, int]] = {}

    src_conn = psycopg2.connect(src_dsn)
    dst_conn = psycopg2.connect(dst_dsn)
    try:
        if apply_schema and not dry_run:
            schema_sql = schema_path.read_text(encoding="utf-8")
            with dst_conn.cursor() as cur:
                cur.execute(schema_sql)
            dst_conn.commit()

        for spec in specs:
            if not _table_exists(src_conn, spec.name):
                summary[spec.name] = {
                    "source_rows": 0,
                    "target_before": 0,
                    "transferred_batches": 0,
                    "inserted": 0,
                    "skipped": 0,
                    "target_after": 0,
                }
                continue
            summary[spec.name] = copy_table(
                src_conn,
                dst_conn,
                spec,
                batch_size=batch_size,
                dry_run=dry_run,
            )
    finally:
        src_conn.close()
        dst_conn.close()

    return summary


def build_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser for database migration."""
    parser = argparse.ArgumentParser(
        description="Idempotent PostgreSQL migration for botdetec (e.g. Neon -> Aiven).",
    )
    parser.add_argument(
        "--source",
        default=None,
        help="Source PostgreSQL URL (default: env SOURCE_DATABASE_URL). Use direct Neon URL (without -pooler).",
    )
    parser.add_argument(
        "--target",
        default=None,
        help="Target PostgreSQL URL (default: env TARGET_DATABASE_URL or DATABASE_URL).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="Rows per INSERT batch (default: 500).",
    )
    parser.add_argument(
        "--no-apply-schema",
        action="store_true",
        help="Skip applying database/schema.sql to the target database before copying.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect source and target row counts without writing to the target database.",
    )
    parser.add_argument(
        "--tables",
        nargs="+",
        default=None,
        help="Optional subset of tables to copy (FK order is preserved automatically).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for migrating botdetec data between PostgreSQL databases."""
    load_project_env()
    args = build_parser().parse_args(argv)

    source_url = args.source or os.getenv("SOURCE_DATABASE_URL")
    target_url = args.target or os.getenv("TARGET_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not source_url:
        print("Fehler: --source oder SOURCE_DATABASE_URL fehlt.", file=sys.stderr)
        return 1
    if not target_url:
        print("Fehler: --target, TARGET_DATABASE_URL oder DATABASE_URL fehlt.", file=sys.stderr)
        return 1

    print(f"Quelle: {mask_db_url(source_url)}")
    print(f"Ziel:   {mask_db_url(target_url)}")
    if args.dry_run:
        print("Modus:  DRY-RUN (keine Schreibvorgänge)\n")

    summary = migrate_database(
        source_url=source_url,
        target_url=target_url,
        batch_size=args.batch_size,
        apply_schema=not args.no_apply_schema,
        dry_run=args.dry_run,
        tables=args.tables,
    )

    print(
        f"{'Tabelle':<16} {'Quelle':>10} {'Ziel vorher':>12} "
        f"{'Neu eingefügt':>14} {'Übersprungen':>13} {'Ziel nachher':>13}"
    )
    print("-" * 82)
    for table_name, stats in summary.items():
        print(
            f"{table_name:<16} {stats['source_rows']:>10} {stats['target_before']:>12} "
            f"{stats['inserted']:>14} {stats['skipped']:>13} {stats['target_after']:>13}"
        )

    if not args.dry_run:
        print("\nMigration abgeschlossen. Empfehlung: danach `python3 main.py recalibrate` ausführen.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
