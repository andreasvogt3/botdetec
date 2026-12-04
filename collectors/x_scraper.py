"""Playwright-based X (Twitter) hashtag collector using the ``SearchTimeline`` GraphQL responses.

The collector uses a browser session that **you** create once by logging in manually with
your own X account (``python main.py x-login``). It then opens the regular X search page in
Chromium, listens to the ``SearchTimeline`` GraphQL JSON responses that the X web app loads
anyway, and normalizes them into exactly the same schema as
:mod:`collectors.x_collector` (``data/raw/x_<hashtag>.json``).

Design boundaries (deliberate):

* No credentials are stored or auto-filled; login (incl. any verification step) is done by
  the user in a visible browser window.
* No identity spoofing / bot-detection evasion: Playwright's real Chromium user agent is used.
* Conservative pacing between scroll steps and an immediate, clean stop on HTTP ``429``,
  login redirects or verification challenges — those are never bypassed.

Note: Automated collection may conflict with X's Terms of Service and can lead to
restrictions on the account used. Use a session you are allowed to use, small volumes,
and only for research purposes.

``playwright`` is imported lazily inside the functions, so importing this module (or
:mod:`collectors.x_collector`) never loads Playwright.
"""

from __future__ import annotations

import contextlib
import json
import random
import sys
import time
from collections import deque
from collections.abc import Iterable, Iterator, Mapping, MutableMapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from collectors.x_source import is_default_x_avatar, resolve_session_file
from core.env import RAW_DATA_DIR, write_json_export
from core.text import clean_hashtag as _clean_hashtag
from core.text import safe_filename_tag as _safe_filename_tag

X_LOGIN_URL = "https://x.com/i/flow/login"
SEARCH_URL_TEMPLATE = "https://x.com/search?q={query}&src=typed_query&f=live"
SEARCH_TIMELINE_MARKER = "SearchTimeline"
VIEWPORT = {"width": 1366, "height": 900}

# Conservative pacing between scroll steps (seconds).
MIN_SCROLL_DELAY = 2.5
MAX_SCROLL_DELAY = 5.5
# Stop after this many consecutive scroll steps without new tweets.
MAX_IDLE_ROUNDS = 3
# Hard safety cap for the number of tweets per run.
MAX_TWEETS_HARD_CAP = 500

_X_DATE_FORMAT = "%a %b %d %H:%M:%S %z %Y"
_CHALLENGE_PATH_MARKERS = ("/account/access", "/i/flow/", "/challenge", "/account/login_challenge")


class XScraperError(RuntimeError):
    """Base error for the Playwright X collector."""


class XSessionMissingError(XScraperError):
    """Raised when no stored X session (storage_state) is available."""


class XSessionExpiredError(XScraperError):
    """Raised when X redirects to the login page (session invalid/expired)."""


class XRateLimitError(XScraperError):
    """Raised when X answers SearchTimeline requests with HTTP 429 before any data arrived."""


class XChallengeError(XScraperError):
    """Raised when X requests an interactive verification. It is never bypassed automatically."""


# ---------------------------------------------------------------------------
# Small helpers (shared with collectors.x_collector conventions)
# ---------------------------------------------------------------------------


def _to_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def parse_x_datetime(value: Any) -> str | None:
    """Convert X web timestamps (``Wed Oct 10 20:19:24 +0000 2018``) to ISO-8601 UTC."""
    if not value:
        return None
    text = str(value).strip()
    for parser in (
        lambda s: datetime.strptime(s, _X_DATE_FORMAT),
        lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")),
    ):
        try:
            dt = parser(text)
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    return None


# ---------------------------------------------------------------------------
# GraphQL payload parsing
# ---------------------------------------------------------------------------


def _unwrap_tweet_result(result: Any) -> Mapping[str, Any] | None:
    """Unwrap ``TweetWithVisibilityResults`` and skip tombstones/unavailable tweets."""
    if not isinstance(result, Mapping):
        return None
    typename = result.get("__typename")
    if typename == "TweetWithVisibilityResults" or (
        "tweet" in result and "legacy" not in result
    ):
        result = result.get("tweet")
        if not isinstance(result, Mapping):
            return None
        typename = result.get("__typename")
    if typename in {"TweetTombstone", "TweetUnavailable"}:
        return None
    if not isinstance(result.get("legacy"), Mapping) or not result.get("rest_id"):
        return None
    return result


def iter_tweet_results(payload: Any) -> Iterator[Mapping[str, Any]]:
    """Yield all top-level ``tweet_results.result`` objects from a SearchTimeline payload.

    The walk is structure-agnostic (covers ``TimelineAddEntries`` entries, modules with
    ``items`` and ``TimelineReplaceEntry``) but does not descend into a found tweet, so quoted
    or retweeted inner tweets are not emitted as separate search hits.
    """
    stack: list[Any] = [payload]
    while stack:
        node = stack.pop()
        if isinstance(node, Mapping):
            tweet_results = node.get("tweet_results")
            if isinstance(tweet_results, Mapping):
                unwrapped = _unwrap_tweet_result(tweet_results.get("result"))
                if unwrapped is not None:
                    yield unwrapped
                continue
            stack.extend(reversed(list(node.values())))
        elif isinstance(node, list):
            stack.extend(reversed(node))


def _pick_count(*values: Any) -> int:
    """Return the first positive integer count, falling back to the first valid 0."""
    first_valid: int | None = None
    for value in values:
        if value is None or isinstance(value, bool):
            continue
        try:
            num = int(value)
        except (TypeError, ValueError):
            continue
        if num > 0:
            return num
        if first_valid is None:
            first_valid = num
    return first_valid if first_valid is not None else 0


def _extract_description_urls(*containers: Any) -> list[Mapping[str, Any]]:
    """Collect t.co URL entities from legacy/profile_bio/core description metadata."""
    urls: list[Mapping[str, Any]] = []
    for container in containers:
        if not isinstance(container, Mapping):
            continue
        entities = container.get("entities")
        if not isinstance(entities, Mapping):
            continue
        desc_entities = entities.get("description")
        if isinstance(desc_entities, Mapping):
            urls.extend(entry for entry in desc_entities.get("urls") or [] if isinstance(entry, Mapping))
        urls.extend(entry for entry in entities.get("urls") or [] if isinstance(entry, Mapping))
    return urls


def _resolve_graphql_location(
    location_obj: Any,
    legacy: Mapping[str, Any],
    core: Mapping[str, Any],
) -> str | None:
    """Resolve user location across modern GraphQL location objects and legacy fields."""
    if isinstance(location_obj, Mapping):
        location = location_obj.get("location")
    elif isinstance(location_obj, str):
        location = location_obj
    else:
        location = None
    return location or legacy.get("location") or core.get("location") or None


def _expand_graphql_description(
    legacy: Mapping[str, Any],
    profile_bio: Mapping[str, Any],
    core: Mapping[str, Any],
) -> str:
    """Extract user bio text and expand any embedded t.co URLs."""
    description = (
        legacy.get("description")
        or (profile_bio.get("description") if isinstance(profile_bio, Mapping) else None)
        or core.get("description")
        or ""
    )
    for url_entity in _extract_description_urls(legacy, profile_bio, core):
        short, expanded = url_entity.get("url"), url_entity.get("expanded_url")
        if short and expanded:
            description = description.replace(short, expanded)
    return description


def normalize_graphql_user(user_result: Any) -> dict[str, Any] | None:
    """Normalize a GraphQL ``User`` result into the x_collector user schema.

    Combines fields from both modern split structures (``core``, ``avatar``, ``location``,
    ``profile_bio``, ``verification``) and ``legacy`` so all 12 user fields are populated.
    """
    if not isinstance(user_result, Mapping) or user_result.get("__typename") not in (None, "User"):
        return None
    author_id = str(user_result.get("rest_id") or "")
    if not author_id:
        return None

    legacy: Mapping[str, Any] = user_result.get("legacy") or {}
    core: Mapping[str, Any] = user_result.get("core") or {}
    avatar: Mapping[str, Any] = user_result.get("avatar") or {}
    verification: Mapping[str, Any] = user_result.get("verification") or {}
    profile_bio: Mapping[str, Any] = user_result.get("profile_bio") or {}

    profile_image_url = (
        avatar.get("image_url")
        or legacy.get("profile_image_url_https")
        or legacy.get("profile_image_url")
        or core.get("profile_image_url_https")
    )
    default_avatar_flag = legacy.get("default_profile_image")
    if not isinstance(default_avatar_flag, bool):
        default_avatar_flag = core.get("default_profile_image")

    return {
        "author_id": author_id,
        "username": core.get("screen_name") or legacy.get("screen_name") or "",
        "name": core.get("name") or legacy.get("name") or "",
        "created_at": parse_x_datetime(core.get("created_at") or legacy.get("created_at")),
        "followers_count": _pick_count(
            legacy.get("followers_count"),
            legacy.get("normal_followers_count"),
            core.get("followers_count"),
            core.get("normal_followers_count"),
            user_result.get("followers_count"),
        ),
        "following_count": _pick_count(
            legacy.get("friends_count"),
            legacy.get("following_count"),
            core.get("friends_count"),
            core.get("following_count"),
            user_result.get("friends_count"),
        ),
        "tweet_count": _pick_count(
            legacy.get("statuses_count"),
            legacy.get("tweet_count"),
            core.get("statuses_count"),
            core.get("tweet_count"),
            user_result.get("statuses_count"),
        ),
        "profile_image_url": profile_image_url,
        "is_default_avatar": is_default_x_avatar(profile_image_url, default_avatar_flag),
        "description": _expand_graphql_description(legacy, profile_bio, core),
        "location": _resolve_graphql_location(user_result.get("location"), legacy, core),
        "verified": bool(
            legacy.get("verified")
            or core.get("verified")
            or verification.get("verified")
            or user_result.get("is_blue_verified")
        ),
    }


def _merge_user_records(existing: Mapping[str, Any], incoming: Mapping[str, Any]) -> dict[str, Any]:
    """Merge two normalized user dicts, preferring non-empty / positive values."""
    merged = dict(existing)
    for key, val in incoming.items():
        cur = merged.get(key)
        if key in {"followers_count", "following_count", "tweet_count"}:
            if _to_int(val) > _to_int(cur):
                merged[key] = _to_int(val)
        elif key == "verified":
            merged[key] = bool(cur) or bool(val)
        elif not cur and val:
            merged[key] = val
    return merged


def _extract_referenced_tweets(
    tweet_result: Mapping[str, Any],
    legacy: Mapping[str, Any],
) -> list[dict[str, str]]:
    """Extract replied_to, quoted, and retweeted references from a GraphQL tweet."""
    referenced: list[dict[str, str]] = []
    if legacy.get("in_reply_to_status_id_str"):
        referenced.append({"type": "replied_to", "id": str(legacy["in_reply_to_status_id_str"])})
    quoted_id = legacy.get("quoted_status_id_str") or (
        (tweet_result.get("quoted_status_result") or {}).get("result") or {}
    ).get("rest_id")
    if quoted_id:
        referenced.append({"type": "quoted", "id": str(quoted_id)})
    retweeted = (legacy.get("retweeted_status_result") or {}).get("result")
    retweeted = _unwrap_tweet_result(retweeted) if retweeted else None
    if retweeted is not None:
        referenced.append({"type": "retweeted", "id": str(retweeted.get("rest_id"))})
    return referenced


def normalize_graphql_tweet(tweet_result: Mapping[str, Any]) -> dict[str, Any] | None:
    """Normalize a GraphQL ``Tweet`` result into the x_collector tweet schema."""
    legacy: Mapping[str, Any] = tweet_result.get("legacy") or {}
    tweet_id = str(tweet_result.get("rest_id") or legacy.get("id_str") or "")
    if not tweet_id:
        return None

    user_result = ((tweet_result.get("core") or {}).get("user_results") or {}).get("result")
    author_id = str(legacy.get("user_id_str") or (user_result or {}).get("rest_id") or "")
    note_text = (
        (((tweet_result.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result") or {})
        .get("text")
    )
    entities: Mapping[str, Any] = legacy.get("entities") or {}
    hashtags = [h.get("text") for h in entities.get("hashtags") or [] if h.get("text")]
    urls = [
        u.get("expanded_url") or u.get("url")
        for u in entities.get("urls") or []
        if u.get("expanded_url") or u.get("url")
    ]
    views = tweet_result.get("views") or {}
    return {
        "tweet_id": tweet_id,
        "author_id": author_id,
        "text": note_text or legacy.get("full_text") or legacy.get("text") or "",
        "hashtags": hashtags,
        "urls": urls,
        "created_at": parse_x_datetime(legacy.get("created_at")),
        "lang": legacy.get("lang"),
        "public_metrics": {
            "retweet_count": _to_int(legacy.get("retweet_count")),
            "reply_count": _to_int(legacy.get("reply_count")),
            "like_count": _to_int(legacy.get("favorite_count")),
            "quote_count": _to_int(legacy.get("quote_count")),
            "bookmark_count": _to_int(legacy.get("bookmark_count")),
            "impression_count": _to_int(views.get("count")),
        },
        "referenced_tweets": _extract_referenced_tweets(tweet_result, legacy),
    }


def parse_search_timeline_payload(
    payload: Any,
    tweets: MutableMapping[str, dict[str, Any]] | None = None,
    users: MutableMapping[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Parse one SearchTimeline GraphQL JSON payload into (tweets_by_id, users_by_id).

    Existing ``tweets``/``users`` mappings can be passed in to accumulate across scroll pages;
    duplicates are skipped by ``tweet_id`` / ``author_id``.
    """
    tweets = tweets if tweets is not None else {}
    users = users if users is not None else {}
    for tweet_result in iter_tweet_results(payload):
        normalized = normalize_graphql_tweet(tweet_result)
        if normalized is None or normalized["tweet_id"] in tweets:
            continue
        user_result = ((tweet_result.get("core") or {}).get("user_results") or {}).get("result")
        user = normalize_graphql_user(user_result)
        if user is not None:
            uid = user["author_id"]
            if uid in users:
                users[uid] = _merge_user_records(users[uid], user)
            else:
                users[uid] = user
            if not normalized["author_id"]:
                normalized["author_id"] = uid
        tweets[normalized["tweet_id"]] = normalized
    return dict(tweets), dict(users)


def build_payload(
    hashtag: str,
    tweets: Iterable[Mapping[str, Any]],
    users: Mapping[str, Mapping[str, Any]],
    scrape_meta: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble the normalized raw export (identical top-level keys as x_collector)."""
    tweet_list = sorted(
        (dict(t) for t in tweets), key=lambda t: t.get("created_at") or "", reverse=True
    )
    referenced_authors = {t["author_id"] for t in tweet_list}
    return {
        "hashtag": _clean_hashtag(hashtag),
        "source": "playwright_scraper",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "tweets": tweet_list,
        "users": {uid: dict(u) for uid, u in users.items() if uid in referenced_authors},
        "scrape_meta": dict(scrape_meta or {}),
    }


# ---------------------------------------------------------------------------
# Browser session & scraping
# ---------------------------------------------------------------------------


def _is_login_url(url: str) -> bool:
    return "/login" in url or "/i/flow/login" in url


def _is_challenge_url(url: str) -> bool:
    return any(marker in url for marker in _CHALLENGE_PATH_MARKERS) and not _is_login_url(url)


def _log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _check_search_page(page: Any) -> None:
    """Abort cleanly if X redirected to login or presented an interactive verification gate."""
    if _is_login_url(page.url):
        raise XSessionExpiredError(
            "X leitet auf die Login-Seite um – die Session ist abgelaufen oder ungültig. "
            "Bitte `python main.py x-login` erneut ausführen."
        )
    if _is_challenge_url(page.url):
        raise XChallengeError(
            "X verlangt eine Verifizierung. Der Collector bricht ab und umgeht diese nicht. "
            "Bitte melde dich mit `python main.py x-login` im sichtbaren Browser neu an."
        )


def _collect_search_timeline_tweets(
    *,
    clean_tag: str,
    target: int,
    session_path: Path,
    headless: bool,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, Any], int]:
    """Open X live search in Playwright and drain ``SearchTimeline`` GraphQL responses."""
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    tweets: dict[str, dict[str, Any]] = {}
    users: dict[str, dict[str, Any]] = {}
    pending: deque[Any] = deque()
    state: dict[str, Any] = {"rate_limited": False, "responses": 0, "http_errors": []}

    def _on_response(response: Any) -> None:
        if "/graphql/" not in response.url or SEARCH_TIMELINE_MARKER not in response.url:
            return
        if response.status == 429:
            state["rate_limited"] = True
        elif response.status >= 400:
            state["http_errors"].append(response.status)
        else:
            pending.append(response)

    def _drain_pending() -> None:
        while pending:
            response = pending.popleft()
            try:
                payload = response.json()
            except (PlaywrightError, json.JSONDecodeError, ValueError):
                continue
            state["responses"] += 1
            parse_search_timeline_payload(payload, tweets, users)

    def _wait_for_pending(max_wait_ms: int = 6500, poll_ms: int = 250) -> None:
        elapsed = 0
        while not pending and not state["rate_limited"] and elapsed < max_wait_ms:
            page.wait_for_timeout(poll_ms)
            elapsed += poll_ms

    url = SEARCH_URL_TEMPLATE.format(query=quote(f"#{clean_tag}"))
    scroll_rounds = 0
    idle_rounds = 0

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        try:
            context = browser.new_context(
                storage_state=str(session_path), viewport=VIEWPORT, locale="de-DE"
            )
            page = context.new_page()
            page.on("response", _on_response)
            _log(f"Öffne X-Suche für #{clean_tag} (Ziel: {target} Tweets) ...")
            page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            _wait_for_pending(max_wait_ms=8000)
            with contextlib.suppress(PlaywrightError):
                page.wait_for_load_state("networkidle", timeout=4000)
            page.wait_for_timeout(random.uniform(MIN_SCROLL_DELAY, MAX_SCROLL_DELAY) * 1000)
            _check_search_page(page)
            _drain_pending()

            max_rounds = max(12, target // 4 + 12)
            while len(tweets) < target and scroll_rounds < max_rounds:
                if state["rate_limited"]:
                    break
                before = len(tweets)
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                if idle_rounds > 0:
                    # Gentle nudge if scrollHeight did not grow yet so X's observer re-fires.
                    page.mouse.wheel(0, random.randint(600, 1200))
                _wait_for_pending(max_wait_ms=6500)
                with contextlib.suppress(PlaywrightError):
                    page.wait_for_load_state("networkidle", timeout=3000)
                page.wait_for_timeout(random.uniform(MIN_SCROLL_DELAY, MAX_SCROLL_DELAY) * 1000)
                scroll_rounds += 1
                _check_search_page(page)
                _drain_pending()
                if len(tweets) == before:
                    idle_rounds += 1
                    if idle_rounds >= MAX_IDLE_ROUNDS:
                        break
                else:
                    idle_rounds = 0
                    _log(f"  {min(len(tweets), target)}/{target} Tweets gesammelt ...")

            # Refresh stored cookies so the session stays valid longer.
            with contextlib.suppress(PlaywrightError):
                context.storage_state(path=str(session_path))
        finally:
            browser.close()

    return tweets, users, state, scroll_rounds


def _validate_scrape_outcome(tweets: Mapping[str, Any], state: Mapping[str, Any]) -> None:
    """Raise on fatal rate limits or zero GraphQL responses after a scrape session."""
    if state["rate_limited"]:
        msg = (
            "X hat die Anfragen mit HTTP 429 (Rate-Limit) beantwortet. "
            "Bitte 15+ Minuten warten und mit weniger Tweets erneut versuchen."
        )
        if not tweets:
            raise XRateLimitError(msg)
        _log(f"Hinweis: {msg} Es werden {len(tweets)} bereits gesammelte Tweets gespeichert.")
    if not tweets and state["responses"] == 0:
        detail = f" (HTTP {sorted(set(state['http_errors']))})" if state["http_errors"] else ""
        raise XScraperError(
            "Keine SearchTimeline-Antworten empfangen" + detail + ". "
            "Möglicherweise blockiert X den Headless-Modus – versuche `--headed` "
            "oder lege die Session mit `python main.py x-login` neu an."
        )


def create_x_session(session_file: str | None = None) -> Path:
    """Open a visible Chromium window for a one-time manual X login and store the session.

    The user logs in (incl. any 2FA / verification step) directly in the browser window.
    After confirming in the terminal, cookies/localStorage are saved via
    ``context.storage_state(path=session_file)``. The file contains session cookies — keep
    it private (it is gitignored).
    """
    from playwright.sync_api import sync_playwright

    session_path = resolve_session_file(session_file)
    session_path.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        try:
            context = browser.new_context(viewport=VIEWPORT, locale="de-DE")
            page = context.new_page()
            page.goto(X_LOGIN_URL, wait_until="domcontentloaded", timeout=60_000)
            print(
                "\nEin Chromium-Fenster wurde geöffnet.\n"
                "1. Melde dich dort manuell mit deinem eigenen X-Account an "
                "(inkl. evtl. 2FA/Verifizierung).\n"
                "2. Warte, bis die X-Startseite (Home-Timeline) angezeigt wird.\n"
                "3. Drücke danach hier im Terminal [Enter], um die Session zu speichern.\n",
                flush=True,
            )
            input("[Enter] nach erfolgreichem Login ... ")

            if _is_login_url(page.url):
                raise XSessionExpiredError(
                    "Login scheint nicht abgeschlossen zu sein (Seite zeigt noch den Login-Flow). "
                    "Session wurde nicht gespeichert."
                )
            cookies = {c.get("name") for c in context.cookies("https://x.com")}
            if "auth_token" not in cookies:
                raise XSessionExpiredError(
                    "Kein X-Login-Cookie gefunden – bitte Login im Browser abschließen und erneut versuchen."
                )
            context.storage_state(path=str(session_path))
        finally:
            browser.close()

    _log(f"X-Session gespeichert: {session_path}")
    return session_path


def scrape_x_hashtag(
    hashtag: str,
    max_tweets: int = 50,
    session_file: str = "data/x_session.json",
    headless: bool = True,
    save: bool = True,
) -> dict[str, Any]:
    """Collect recent tweets + author metadata for a hashtag via SearchTimeline GraphQL responses.

    Args:
        hashtag: Target hashtag (with or without leading ``#``).
        max_tweets: Number of tweets to collect (capped at ``MAX_TWEETS_HARD_CAP``).
        session_file: Path to the ``storage_state`` JSON created by :func:`create_x_session`.
        headless: Run Chromium without a visible window (default ``True``).
        save: Persist the payload to ``data/raw/x_<hashtag>.json``.

    Returns:
        Normalized payload with ``source="playwright_scraper"``.

    Raises:
        XSessionMissingError, XSessionExpiredError, XChallengeError, XRateLimitError.
    """
    clean_tag = _clean_hashtag(hashtag)
    target = max(1, min(int(max_tweets), MAX_TWEETS_HARD_CAP))
    session_path = resolve_session_file(session_file)
    if not session_path.is_file():
        raise XSessionMissingError(
            f"Keine X-Session gefunden ({session_path}). "
            "Lege sie einmalig mit `python main.py x-login` an."
        )

    started = time.monotonic()
    tweets, users, state, scroll_rounds = _collect_search_timeline_tweets(
        clean_tag=clean_tag,
        target=target,
        session_path=session_path,
        headless=headless,
    )
    _validate_scrape_outcome(tweets, state)

    ordered = sorted(tweets.values(), key=lambda t: t.get("created_at") or "", reverse=True)[:target]
    payload = build_payload(
        clean_tag,
        ordered,
        users,
        scrape_meta={
            "collector": "playwright_graphql_search_timeline",
            "requested_tweets": target,
            "graphql_responses": state["responses"],
            "scroll_rounds": scroll_rounds,
            "rate_limited": state["rate_limited"],
            "duration_seconds": round(time.monotonic() - started, 1),
        },
    )
    if save:
        output_path = RAW_DATA_DIR / f"x_{_safe_filename_tag(clean_tag)}.json"
        if not payload["tweets"] and output_path.is_file():
            _log(
                f"Warnung: 0 Tweets für #{clean_tag} gesammelt – bestehende Datei {output_path} "
                "wird nicht überschrieben (Session evtl. abgelaufen oder gesperrt)."
            )
        else:
            write_json_export(payload, output_path)
            _log(f"Gespeichert: {output_path} ({len(payload['tweets'])} Tweets, {len(payload['users'])} User)")
    return payload
