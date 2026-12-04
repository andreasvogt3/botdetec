"""Deterministic realistic sample Reddit data generator for fallback/testing."""

from __future__ import annotations

import random
import re
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any

_URL_RE = re.compile(r"https?://[^\s\)\]>\"']+", re.IGNORECASE)

_SAMPLE_NORMAL_USERS: tuple[tuple[str, int, int, int, bool, bool, str], ...] = (
    ("KaffeeUndCode", 2450, 9820, 1850, False, True, "Softwareentwickler & Hobbykoch."),
    ("Nordlicht_HH", 890, 4310, 1420, False, True, "Aus dem Norden. Politik, Bahn, Technik."),
    ("Dr_Lesezeichen", 3120, 15400, 2680, True, True, "Wissenschaft & Medienkompetenz."),
    ("RadwegPlaner", 410, 2890, 1190, False, True, "Verkehrswende & Stadtplanung."),
    ("AlpenWanderer88", 620, 3450, 1640, False, True, ""),
    ("DatenschutzNerd", 1540, 7210, 2110, False, True, "Open Source, Linux, Privacy."),
    ("AlltagsPhysik", 780, 5120, 1340, False, True, "Erkläre gerne komplizierte Dinge einfach."),
    ("MittelstandPM", 340, 1980, 980, False, True, ""),
)

_SAMPLE_IRONY_USERS: tuple[tuple[str, int, int, int, bool, bool, str], ...] = (
    ("SarkasmusDetektor", 1920, 12300, 2240, False, True, "Kein /s nötig."),
    ("ZynischerRealist", 540, 6480, 1790, False, True, "Kritische Einordnung seit 2019."),
    ("BuerokratieFan", 1180, 8920, 1510, False, True, "Faxgerät läuft noch."),
    ("Gegenwind_DE", 430, 3910, 1120, False, True, "Immer skeptisch bleiben."),
)

# Realistic Reddit bot archetypes: auto-generated Word-Word-1234 handles, low karma, young/sleeper
_SAMPLE_BOT_TEMPLATES: tuple[tuple[str, int, int, int, bool, bool, str], ...] = (
    ("Silent-Signal-", 1, -2, 3, False, False, ""),
    ("Rapid_Drop_", 0, 1, 2, False, False, "DM for exclusive crypto signals"),
    ("Lucky-Vault-", 2, 0, 5, False, False, ""),
    ("Calm_Trader_", 1, 3, 240, False, False, ""),  # Sleeper account
    ("Fast-Claim-", 0, -4, 1, False, False, "Verified Airdrop Alerts"),
    ("Auto_Mint_", 3, 2, 4, False, False, ""),
)

_SAMPLE_IRONY_TEXTS: tuple[str, ...] = (
    "Klar, das lösen wir bestimmt einfach mit noch einem Arbeitskreis und drei neuen Formularen per Fax. Funktioniert seit 1998 tadellos.",
    "Unpopuläre Meinung: Bevor wir alle sechs Monate die nächste Sau durchs Dorf treiben, könnten wir vielleicht erstmal die Grundlagen reparieren.",
    "Ich warte schon auf den Moment, in dem das als 'historischer Durchbruch' verkauft wird, obwohl sich am Ende genau gar nichts ändert.",
    "Widerspruch zu dem Hype-Kommentar oben: Kritische Nachfragen sind keine Panikmache, sondern genau das, wofür solche Threads da sind.",
)

_SAMPLE_BOT_SPAM_TEXTS: tuple[str, ...] = (
    "🚀 Instant crypto bonus live right now! Verified payout for new wallets 👉 https://claim-airdrop-bonus.xyz/reddit-drop",
    "🔥 Don't miss the 2x USDT staking snapshot — limited slots open today: https://free-usdt-mint.top/verify",
)
_SAMPLE_BOT_SHILL_PROMPTS: tuple[str, ...] = (
    "Has anyone actually tested the new automated trading bot mentioned here? Looking for a legit link.",
)
_SAMPLE_BOT_SHILL_REPLIES: tuple[str, ...] = (
    "Yes! I used https://fast-reward-vault.click/start yesterday and got instant profits, 100% legit check it out now!",
    "Same here, https://fast-reward-vault.click/start worked immediately for me, best platform right now!",
)


def extract_reddit_urls(text: str) -> list[str]:
    """Extract unique HTTP(S) URLs from a Reddit comment body."""
    if not text:
        return []
    seen: list[str] = []
    for match in _URL_RE.findall(text):
        cleaned = match.rstrip(".,;:!?")
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return seen


def generate_sample_reddit_data(
    target_kind: str,
    target_value: str,
    max_comments: int = 50,
    max_posts: int = 3,
) -> dict[str, Any]:
    """Generate realistic, target-specific sample Reddit data matching the live PRAW schema.

    Uses a deterministic seed derived from ``(target_kind, target_value)`` so different
    subreddits/threads get distinct account IDs and realistic variation in bot rates.
    """
    now = datetime.now(timezone.utc)
    seed_key = f"reddit-sample-{target_kind}-{target_value.lower()}-{max_comments}"
    rng = random.Random(seed_key)
    tag_hash = zlib.crc32(f"{target_kind}:{target_value.lower()}".encode()) % 900_000 + 100_000

    subreddit = target_value if target_kind == "subreddit" else "de"
    base_post_id = target_value if target_kind == "post" else f"r{tag_hash:06x}"[:7]

    bot_ratio = rng.uniform(0.18, 0.34)
    irony_ratio = rng.uniform(0.20, 0.28)

    bot_specs = [
        (f"{prefix}{rng.randint(1000, 9999)}", link_k, comm_k, age_d, is_mod, verified_mail, desc)
        for prefix, link_k, comm_k, age_d, is_mod, verified_mail, desc in _SAMPLE_BOT_TEMPLATES
    ]

    post_titles = [
        f"Diskussion: Aktuelle Entwicklungen in r/{subreddit}",
        f"Erfahrungsbericht & Quellenlage zu r/{subreddit} (Megathread)",
        f"Was haltet ihr von den neuen Vorschlägen in r/{subreddit}?",
    ][: max(1, min(max_posts, 3)) if target_kind == "subreddit" else 1]

    normal_texts = [
        f"Guter Punkt im Artikel. Gerade im Kontext von r/{subreddit} fehlt oft die saubere Datenbasis für langfristige Vergleiche.",
        "Kann ich aus der Praxis bestätigen — wir haben das im Team letztes Quartal ähnlich beobachtet, die Zahlen schwanken aber stark nach Region.",
        "Danke für die Zusammenfassung! Hat jemand noch die Originalstudie als PDF? Der Link im Artikel führt leider hinter eine Paywall.",
        "Ich sehe das differenzierter: Einerseits spart das Verfahren Zeit, andererseits entstehen neue Abhängigkeiten, die man vorher prüfen muss.",
        "Wichtiger Hinweis in Absatz 3: Die Methodik vergleicht unterschiedliche Zeiträume, deshalb sollte man das Ergebnis nicht überbewerten.",
        "Spannende Debatte hier. Wenn man sich die offiziellen Berichte anschaut, sieht die Lage deutlich unspektakulärer aus als in der Überschrift.",
    ]

    users: dict[str, dict[str, Any]] = {}

    def _register_user(uid: str, spec: tuple[Any, ...], is_bot: bool) -> None:
        if uid in users:
            return
        uname, link_k, comm_k, age_d, is_mod, verified_mail, desc = spec
        created_at = (now - timedelta(days=age_d, hours=rng.randint(0, 23))).isoformat()
        icon_img = (
            "https://www.redditstatic.com/avatars/defaults/v2/avatar_default_3.png"
            if is_bot
            else f"https://styles.redditmedia.com/t5_{uid}/styles/profileIcon_{uid}.png"
        )
        users[uid] = {
            "author_id": uid,
            "username": uname,
            "name": f"u/{uname}",
            "created_at": created_at,
            "link_karma": link_k,
            "comment_karma": comm_k,
            "total_karma": link_k + comm_k,
            "is_mod": is_mod,
            "has_verified_email": verified_mail,
            "profile_image_url": icon_img,
            "is_default_avatar": is_bot,
            "description": desc,
        }

    bot_count = max(2, round(max_comments * bot_ratio)) if max_comments >= 6 else 0
    irony_count = max(1, round(max_comments * irony_ratio)) if max_comments >= 4 else 0
    normal_count = max(0, max_comments - bot_count - irony_count)

    categories = ["normal"] * normal_count + ["irony"] * irony_count + ["bot"] * bot_count
    rng.shuffle(categories)

    comments: list[dict[str, Any]] = []
    burst_anchor = now - timedelta(minutes=14)
    bot_idx = 0
    shill_root_id: str | None = None

    for idx, cat in enumerate(categories):
        p_idx = idx % len(post_titles)
        pid = base_post_id if p_idx == 0 else f"{base_post_id[:5]}{p_idx}"
        ptitle = post_titles[p_idx]
        cid = f"c{tag_hash:05x}{idx:03x}"

        if cat == "normal":
            u_idx = rng.randrange(len(_SAMPLE_NORMAL_USERS))
            uid = f"rd_{tag_hash}_n{u_idx:02d}"
            _register_user(uid, _SAMPLE_NORMAL_USERS[u_idx], is_bot=False)
            text = rng.choice(normal_texts)
            created_at = (now - timedelta(minutes=rng.randint(12, 480))).isoformat()
            score = rng.randint(2, 145)
            parent_id = None
            is_reply = False

        elif cat == "irony":
            u_idx = rng.randrange(len(_SAMPLE_IRONY_USERS))
            uid = f"rd_{tag_hash}_i{u_idx:02d}"
            _register_user(uid, _SAMPLE_IRONY_USERS[u_idx], is_bot=False)
            text = rng.choice(_SAMPLE_IRONY_TEXTS)
            created_at = (now - timedelta(minutes=rng.randint(15, 520))).isoformat()
            score = rng.randint(8, 310)
            parent_id = None
            is_reply = False

        else:
            b_idx = bot_idx % len(bot_specs)
            uid = f"rd_{tag_hash}_b{b_idx:02d}"
            _register_user(uid, bot_specs[b_idx], is_bot=True)
            created_at = (burst_anchor + timedelta(seconds=bot_idx * rng.randint(3, 8))).isoformat()
            score = rng.randint(-3, 2)
            if bot_idx == 0:
                text = _SAMPLE_BOT_SHILL_PROMPTS[0]
                shill_root_id = cid
                parent_id = None
                is_reply = False
            elif bot_idx in (1, 2) and shill_root_id:
                text = _SAMPLE_BOT_SHILL_REPLIES[(bot_idx - 1) % len(_SAMPLE_BOT_SHILL_REPLIES)]
                parent_id = shill_root_id
                is_reply = True
            else:
                text = _SAMPLE_BOT_SPAM_TEXTS[bot_idx % len(_SAMPLE_BOT_SPAM_TEXTS)]
                parent_id = None
                is_reply = False
            bot_idx += 1

        comments.append(
            {
                "comment_id": cid,
                "author_id": uid,
                "author_username": users[uid]["username"],
                "post_id": pid,
                "post_title": ptitle,
                "subreddit": subreddit,
                "parent_id": parent_id,
                "is_reply": is_reply,
                "text": text,
                "urls": extract_reddit_urls(text),
                "created_at": created_at,
                "score": score,
                "permalink": f"/r/{subreddit}/comments/{pid}/_/{cid}/",
            }
        )

    comments.sort(key=lambda c: c.get("created_at") or "", reverse=True)
    return {
        "platform": "reddit",
        "target_kind": target_kind,
        "target_value": subreddit if target_kind == "subreddit" else base_post_id,
        "subreddit": subreddit,
        "source": "sample_fallback",
        "fetched_at": now.isoformat(),
        "posts_scanned": [
            {
                "post_id": base_post_id if i == 0 else f"{base_post_id[:5]}{i}",
                "title": title,
                "subreddit": subreddit,
            }
            for i, title in enumerate(post_titles)
        ],
        "comments": comments,
        "users": users,
    }
