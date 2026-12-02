"""Read-only / admin access gate for public dashboard deployments.

Configuration (environment variable or ``st.secrets``):
    READ_ONLY       "true" disables all write actions (live scans, watchlist edits, Danger Zone).
    ADMIN_PASSWORD  if set, write actions stay locked until unlocked via the sidebar.
Viewing, filtering, comparing, dossiers and CSV/JSON exports are never restricted.
"""

from __future__ import annotations

import hmac
import os

import streamlit as st

_UNLOCK_KEY = "_admin_unlocked"


def _get_setting(name: str, default: str = "") -> str:
    value = os.getenv(name)
    if value is None:
        try:
            value = st.secrets.get(name)  # type: ignore[assignment]
        except Exception:  # no secrets.toml present
            value = None
    return default if value is None else str(value)


def is_read_only() -> bool:
    """Return True if READ_ONLY is enabled globally."""
    return _get_setting("READ_ONLY", "false").strip().lower() in {"1", "true", "yes", "on"}


def admin_password() -> str:
    return _get_setting("ADMIN_PASSWORD", "")


def is_write_locked() -> bool:
    """Return True if write actions (scans, deletes) must be hidden."""
    if is_read_only():
        return True
    return bool(admin_password()) and not st.session_state.get(_UNLOCK_KEY, False)


def render_admin_unlock() -> None:
    """Render a small sidebar box to unlock admin actions via ADMIN_PASSWORD."""
    if is_read_only():
        with st.sidebar:
            st.caption("🔒 Read-Only-Modus — Live-Scans laufen automatisch über GitHub Actions.")
        return
    pw = admin_password()
    if not pw:
        return
    with st.sidebar:
        if st.session_state.get(_UNLOCK_KEY):
            st.caption("🔓 Admin-Modus aktiv")
            if st.button("Admin sperren", key="admin_lock", width="stretch"):
                st.session_state[_UNLOCK_KEY] = False
                st.rerun()
            return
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
        st.info("🔒 Read-Only-Modus: Live-Scans laufen automatisch über GitHub Actions (täglich 06:00 UTC).")
    else:
        st.info("🔒 Live-Scans, Watchlist-Bearbeitung und Danger Zone sind gesperrt. "
                "Bitte in der Sidebar mit dem Admin-Passwort entsperren.")
