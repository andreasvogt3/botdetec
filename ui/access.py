"""Read-only, admin access gate, and Public Privacy Mode for dashboard deployments.

Configuration (environment variable or ``st.secrets``):
    READ_ONLY            "true" disables all write actions (live scans, watchlist edits, Danger Zone).
    ADMIN_PASSWORD       if set, write actions (and unmasked PII) stay locked until unlocked via the sidebar.
    PUBLIC_PRIVACY_MODE  "true"/"false" overrides privacy masking. Defaults to active whenever
                         ``is_write_locked()`` is True (public deployments), hiding real handles,
                         raw post texts, external profile/post links, and PII CSV/JSON exports.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from collections.abc import Mapping
from typing import Any

import streamlit as st

from core.constants import PLATFORM_SHORT_TAGS

_UNLOCK_KEY = "_admin_unlocked"

_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off"}

_PII_METADATA_KEYS: frozenset[str] = frozenset(
    {
        "title",
        "customUrl",
        "custom_url",
        "description",
        "username",
        "name",
        "screen_name",
        "display_name",
        "bio",
        "location",
        "profile_image_url",
        "avatar_url",
        "url",
        "channel_url",
    }
)


def _get_setting(name: str, default: str = "") -> str:
    value = os.getenv(name)
    if value is None:
        try:
            value = st.secrets.get(name)
        except Exception:  # no secrets.toml present
            value = None
    return default if value is None else str(value)


def is_read_only() -> bool:
    """Return True if READ_ONLY is enabled globally."""
    return _get_setting("READ_ONLY", "false").strip().lower() in _TRUTHY


def admin_password() -> str:
    return _get_setting("ADMIN_PASSWORD", "")


def is_write_locked() -> bool:
    """Return True if write actions (scans, deletes) must be hidden."""
    if is_read_only():
        return True
    return bool(admin_password()) and not st.session_state.get(_UNLOCK_KEY, False)


def is_privacy_mode() -> bool:
    """Return True when PII (handles, post texts, raw exports) must be masked for public viewers.

    Defaults to ``is_write_locked()`` so public/read-only deployments automatically
    protect personal data while local developer runs stay unmasked.
    """
    raw = _get_setting("PUBLIC_PRIVACY_MODE", "").strip().lower()
    if raw in _FALSY:
        return False
    if raw in _TRUTHY:
        admin_unlocked = not is_read_only() and bool(admin_password()) and bool(st.session_state.get(_UNLOCK_KEY, False))
        return not admin_unlocked
    return is_write_locked()


def is_permanent_privacy_mode() -> bool:
    """Return True if privacy mode is permanently enforced (READ_ONLY with no admin unlock)."""
    return is_read_only() and is_privacy_mode()


def pseudonymize_account(account_id: str, platform: str = "") -> str:
    """Return a stable, non-reversible display pseudonym (e.g. ``YT-Account #A4F9C2``)."""
    aid = str(account_id or "").strip()
    plat = str(platform or "").strip().lower()
    if not plat and ":" in aid:
        plat = aid.split(":", 1)[0].strip().lower()
    tag = PLATFORM_SHORT_TAGS.get(plat, plat.upper() if plat else "ACC")
    digest = hashlib.blake2b(aid.encode("utf-8"), digest_size=3).hexdigest().upper()
    return f"{tag}-Account #{digest}"


def format_public_handle(
    account_id: str,
    handle: str | None = None,
    platform: str = "",
    *,
    privacy_mode: bool | None = None,
) -> str:
    """Return pseudonymized handle in privacy mode, otherwise the real handle or account ID."""
    active = is_privacy_mode() if privacy_mode is None else bool(privacy_mode)
    if active:
        return pseudonymize_account(account_id, platform)
    return str(handle or account_id)


def redact_post_text(
    text: str | None,
    *,
    privacy_mode: bool | None = None,
    text_len: int | None = None,
) -> str:
    """Redact raw user-authored post/comment text in privacy mode."""
    active = is_privacy_mode() if privacy_mode is None else bool(privacy_mode)
    raw = str(text or "")
    if not active:
        return raw
    length = int(text_len) if text_len is not None else len(raw.strip())
    return f"[Originaltext im öffentlichen Modus ausgeblendet · {length} Zeichen]"


def sanitize_profile_metadata(
    profile_meta: Mapping[str, Any],
    *,
    privacy_mode: bool | None = None,
) -> dict[str, Any]:
    """Strip identifying profile metadata keys in privacy mode."""
    active = is_privacy_mode() if privacy_mode is None else bool(privacy_mode)
    if not active:
        return dict(profile_meta)
    return {
        k: v
        for k, v in profile_meta.items()
        if str(k) not in _PII_METADATA_KEYS
    }


def render_admin_unlock() -> None:
    """Render a small sidebar box to unlock admin actions via ADMIN_PASSWORD."""
    if is_read_only():
        with st.sidebar:
            st.caption("🔒 Read-Only-Modus — Live-Scans laufen automatisch über GitHub Actions.")
            if is_privacy_mode():
                st.caption(
                    "🛡️ Datenschutz-Modus aktiv — Handles pseudonymisiert, "
                    "Originaltexte & Roh-Exporte ausgeblendet."
                )
        return
    pw = admin_password()
    if not pw:
        if is_privacy_mode():
            with st.sidebar:
                st.caption(
                    "🛡️ Datenschutz-Modus aktiv — Handles pseudonymisiert, "
                    "Originaltexte & Roh-Exporte ausgeblendet."
                )
        return
    with st.sidebar:
        if st.session_state.get(_UNLOCK_KEY):
            st.caption("🔓 Admin-Modus aktiv (Vollansicht)")
            if st.button("Admin sperren", key="admin_lock", width="stretch"):
                st.session_state[_UNLOCK_KEY] = False
                st.rerun()
            return
        if is_privacy_mode():
            st.caption(
                "🛡️ Datenschutz-Modus aktiv — Handles pseudonymisiert, "
                "Originaltexte & Roh-Exporte ausgeblendet."
            )
        with st.expander("🔒 Admin entsperren", expanded=False):
            entered = st.text_input("Admin-Passwort", type="password", key="admin_pw_input")
            if st.button("Entsperren", key="admin_unlock", width="stretch"):
                if hmac.compare_digest(entered.encode(), pw.encode()):
                    st.session_state[_UNLOCK_KEY] = True
                    st.rerun()
                else:
                    st.error("Falsches Passwort.")


def render_locked_notice() -> None:
    """Explain why write actions are unavailable."""
    if is_read_only():
        st.info("🔒 Read-Only-Modus: Live-Scans laufen automatisch über GitHub Actions.")
    else:
        st.info(
            "🔒 Live-Scans, Watchlist-Bearbeitung und Danger Zone sind gesperrt. "
            "Bitte in der Sidebar mit dem Admin-Passwort entsperren."
        )
