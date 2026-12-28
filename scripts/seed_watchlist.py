"""Seed the conflict-monitoring watchlist (Ukraine · Nahost · Iran · USA/Kuba & Venezuela · Indopazifik) into Neon.

Idempotent: existing targets are left untouched (so UI edits / deactivations survive)
unless ``--update`` is passed, which overwrites their config (tier/interval/limits).

Tiers drive the scan cadence used by ``main.py scan-watchlist --due-only``:
    P1 -> every 6 h, P2 -> every 24 h, P3 -> every 168 h (weekly).
X hashtags are seeded too but are never scanned by the scheduled GitHub Action
(it runs with ``--exclude-platform x``); scan them manually with
``python3 main.py scan-watchlist --platform x``.

Usage:
    python3 scripts/seed_watchlist.py            # insert missing targets only
    python3 scripts/seed_watchlist.py --update   # also refresh config of existing targets
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database.db_client import DatabaseClient

TIER_CONFIG: dict[str, dict[int, dict[str, Any]]] = {
    "youtube": {
        1: {"interval_hours": 6, "max_videos": 3, "max_items": 200, "min_new_posts": 100, "exclude_shorts": True},
        2: {"interval_hours": 24, "max_videos": 3, "max_items": 100, "min_new_posts": 50, "exclude_shorts": True},
        3: {"interval_hours": 168, "max_videos": 5, "max_items": 100, "min_new_posts": 50, "exclude_shorts": True},
    },
    "reddit": {
        1: {"interval_hours": 6, "max_posts": 3, "max_items": 200, "min_new_posts": 100},
        2: {"interval_hours": 24, "max_posts": 3, "max_items": 100, "min_new_posts": 50},
        3: {"interval_hours": 168, "max_posts": 5, "max_items": 100, "min_new_posts": 50},
    },
    "x": {
        1: {"interval_hours": 24, "max_items": 50, "min_new_posts": 50},
        2: {"interval_hours": 24, "max_items": 50, "min_new_posts": 50},
        3: {"interval_hours": 168, "max_items": 50, "min_new_posts": 50},
    },
}

# (platform, target, tier, label/note)
SEED: list[tuple[str, str, int, str]] = [
    # --- YouTube: German ---
    ("youtube", "@tagesschau", 1, "tagesschau"),
    ("youtube", "@WELTNachrichtensender", 1, "WELT Nachrichtensender"),
    ("youtube", "@BILD", 1, "BILD"),
    ("youtube", "@ntv_de", 1, "n-tv"),
    ("youtube", "@ZDFheute", 2, "ZDFheute Nachrichten"),
    ("youtube", "@phoenix", 2, "phoenix"),
    ("youtube", "@DerSpiegel", 2, "DER SPIEGEL"),
    ("youtube", "@TiloJung", 2, "Jung & Naiv"),
    ("youtube", "@NiusLive", 2, "NIUS LIVE"),
    ("youtube", "@ServusTV", 3, "ServusTV On"),
    ("youtube", "@milgeschichte", 3, "milgeschichte"),
    ("youtube", "@ben_ungeskriptet", 3, "Ben ungeskriptet"),
    # --- YouTube: international ---
    ("youtube", "@AlJazeeraEnglish", 1, "Al Jazeera English"),
    ("youtube", "@DWNews", 1, "DW News"),
    ("youtube", "@BBCNews", 2, "BBC News"),
    ("youtube", "@i24NEWS_EN", 2, "i24NEWS English"),
    ("youtube", "@PressTV", 2, "Press TV"),
    ("youtube", "@KyivIndependent", 2, "Kyiv Independent"),
    ("youtube", "@CGTNEurope", 2, "CGTN Europe"),
    ("youtube", "@TaiwanPlusNews", 3, "TaiwanPlus News"),
    # --- Reddit ---
    ("reddit", "r/worldnews", 1, "r/worldnews"),
    ("reddit", "r/UkraineWarVideoReport", 1, "r/UkraineWarVideoReport"),
    ("reddit", "r/ukraine", 1, "r/ukraine"),
    ("reddit", "r/IsraelPalestine", 1, "r/IsraelPalestine"),
    ("reddit", "r/cuba", 1, "r/cuba"),
    ("reddit", "r/CombatFootage", 2, "r/CombatFootage"),
    ("reddit", "r/geopolitics", 2, "r/geopolitics"),
    ("reddit", "r/iran", 2, "r/iran"),
    ("reddit", "r/venezuela", 2, "r/venezuela"),
    ("reddit", "r/LatinAmerica", 2, "r/LatinAmerica"),
    ("reddit", "r/Palestine", 2, "r/Palestine"),
    ("reddit", "r/Israel", 2, "r/Israel"),
    ("reddit", "r/taiwan", 3, "r/taiwan"),
    ("reddit", "r/China", 3, "r/China"),
    ("reddit", "r/europe", 3, "r/europe"),
    ("reddit", "r/de", 3, "r/de"),
    # --- X (manual scans only) ---
    ("x", "#Iran", 1, "#Iran"),
    ("x", "#Gaza", 1, "#Gaza"),
    ("x", "#Ukraine", 1, "#Ukraine"),
    ("x", "#Cuba", 1, "#Cuba"),
    ("x", "#Israel", 2, "#Israel"),
    ("x", "#Taiwan", 2, "#Taiwan"),
    ("x", "#Havana", 2, "#Havana"),
    ("x", "#Kuba", 2, "#Kuba"),
    ("x", "#Venezuela", 2, "#Venezuela"),
    ("x", "#WW3", 2, "#WW3"),
    ("x", "#IStandWithIsrael", 3, "#IStandWithIsrael"),
    ("x", "#FreePalestine", 3, "#FreePalestine"),
    ("x", "#StandWithUkraine", 3, "#StandWithUkraine"),
    ("x", "#Novorossiya", 3, "#Novorossiya"),
]


def build_config(platform: str, tier: int) -> dict[str, Any]:
    cfg = {"tier": tier, **TIER_CONFIG[platform][tier]}
    if platform == "x":
        cfg["manual_only"] = True
    return cfg


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--update", action="store_true", help="Overwrite config of existing targets.")
    args = parser.parse_args()

    added = updated = skipped = 0
    with DatabaseClient() as db:
        dedup = db.deduplicate_watchlist_items()
        if dedup["normalized"] or dedup["deleted"]:
            print(
                f"CLEAN  {dedup['normalized']} normalisiert, {dedup['deleted']} Duplikat(e) entfernt."
            )
        existing = {
            (
                str(row["platform"]),
                db._canonicalize_watchlist_target(str(row["platform"]), str(row["target_value"])).lower(),
            )
            for row in db.list_watchlist_items()
        }
        for platform, target, tier, label in SEED:
            canonical = db._canonicalize_watchlist_target(platform, target).lower()
            key = (platform, canonical)
            if key in existing and not args.update:
                skipped += 1
                continue
            db.add_watchlist_item(
                platform=platform,
                target_value=target,
                display_label=label,
                config=build_config(platform, tier),
                is_active=True,
            )
            if key in existing:
                updated += 1
            else:
                added += 1
            print(f"{'UPDATE' if key in existing else 'ADD   '} [{platform}] P{tier} {target}")

    print(f"Fertig: {added} neu, {updated} aktualisiert, {skipped} unverändert.")


if __name__ == "__main__":
    main()
