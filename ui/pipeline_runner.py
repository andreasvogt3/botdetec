"""Subprocess CLI pipeline runners, source status badges, and batch scan progress helper."""

from __future__ import annotations

import html
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from typing import TypeVar

import streamlit as st

from collectors.reddit_source import parse_reddit_target, resolve_reddit_source
from collectors.x_source import resolve_x_source
from collectors.youtube_source import parse_youtube_target
from core.env import PROJECT_ROOT, RAW_DATA_DIR
from ui.cache import clear_all_dashboard_caches
from ui.dashboard_data import safe_filename_tag

T = TypeVar("T")


def render_source_status_html(prefix: str, color: str, label: str, reason: str) -> str:
    """Build the shared compact HTML status bar for X and Reddit collector sources."""
    return (
        "<div style='height: 36px; display:flex; align-items:center; gap:8px; font-size:0.78rem; color:#94A3B8;'>"
        f"<span style='color:{color}; font-size:0.9rem;'>●</span>"
        f"<span><b style='color:#E2E8F0;'>{html.escape(prefix)}: {html.escape(label)}</b>"
        f" <span style='color:#64748B;'>· {html.escape(reason)}</span></span></div>"
    )


def render_x_source_status() -> str:
    """Build a compact HTML status line showing which X data source is active (no Playwright import)."""
    try:
        status = resolve_x_source()
    except ValueError as exc:
        color, label, reason = "#EF4444", "Ungültige Konfiguration", str(exc)
    else:
        color = {"api": "#14B8A6", "playwright": "#38BDF8", "sample": "#F59E0B"}.get(
            status.resolved, "#64748B"
        )
        label = status.label
        reason = status.reason
        if status.resolved == "playwright" and not status.has_session:
            color, reason = "#EF4444", "keine Session-Datei – `python main.py x-login` ausführen"
        elif status.resolved == "unconfigured":
            color = "#F59E0B"
            reason = "für echte Daten `python main.py x-login` oder X_BEARER_TOKEN (Demo: X_DATA_SOURCE=sample)"
        elif status.resolved == "sample" and status.requested == "auto":
            reason = "Demo-Daten · für echte Daten `python main.py x-login` oder X_BEARER_TOKEN"
    return render_source_status_html("X-Datenquelle", color, label, reason)


def render_reddit_source_status() -> str:
    """Build a compact HTML status line showing the active Reddit source (no praw import)."""
    try:
        status = resolve_reddit_source()
    except ValueError as exc:
        color, label, reason = "#EF4444", "Ungültige Konfiguration", str(exc)
    else:
        color = {"api": "#14B8A6", "arctic_shift": "#38BDF8", "sample": "#F59E0B"}.get(
            status.resolved, "#64748B"
        )
        label, reason = status.label, status.reason
    return render_source_status_html("Reddit-Quelle", color, label, reason)


def run_cli(args: Sequence[str]) -> tuple[bool, str]:
    """Execute a CLI command in an isolated subprocess under PROJECT_ROOT with UTF-8 stdio."""
    cmd = [sys.executable, "main.py", *args]
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    proc = subprocess.run(
        cmd,
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    log = f"$ {' '.join(cmd)}\n{proc.stdout}\n{proc.stderr}".strip()
    return proc.returncode == 0, log


def run_live_pipeline(
    platform: str,
    target: str,
    max_items: int,
    max_videos: int = 3,
    exclude_shorts: bool = False,
) -> tuple[bool, str]:
    """Run collector + analyze pipeline in isolated subprocesses and return (ok, combined_log)."""
    cleaned_target = target.strip()
    logs: list[str] = []

    if platform == "youtube":
        kind, value = parse_youtube_target(cleaned_target)
        if kind == "video_id":
            ok_fetch, log_fetch = run_cli(
                ["fetch-youtube", "--video-id", value, "--max", str(max_items)]
            )
            logs.append(log_fetch)
            if not ok_fetch:
                return False, "\n\n".join(logs)

            raw_file = RAW_DATA_DIR / f"youtube_{value}.json"
            ok_ana, log_ana = run_cli(["analyze", "--input", str(raw_file)])
            logs.append(log_ana)
            return ok_ana, "\n\n".join(logs)

        ch_args = [
            "fetch-youtube",
            "--channel",
            cleaned_target,
            "--videos",
            str(max_videos),
            "--max",
            str(max_items),
        ]
        if exclude_shorts:
            ch_args.append("--exclude-shorts")
        ok_ch, log_ch = run_cli(ch_args)
        logs.append(log_ch)
        return ok_ch, "\n\n".join(logs)

    if platform == "reddit":
        kind, value = parse_reddit_target(cleaned_target)
        if kind == "subreddit":
            rd_args = [
                "fetch-reddit",
                "--subreddit",
                value,
                "--posts",
                str(max_videos),
                "--max",
                str(max_items),
            ]
            raw_file = RAW_DATA_DIR / f"reddit_sub_{safe_filename_tag(value)}.json"
        else:
            rd_args = [
                "fetch-reddit",
                "--post",
                value,
                "--max",
                str(max_items),
            ]
            raw_file = RAW_DATA_DIR / f"reddit_post_{safe_filename_tag(value)}.json"
        ok_fetch, log_fetch = run_cli(rd_args)
        logs.append(log_fetch)
        if not ok_fetch:
            return False, "\n\n".join(logs)
        ana_args = ["analyze", "--input", str(raw_file)]
        if resolve_reddit_source().resolved == "sample":
            ana_args.append("--allow-sample")
        ok_ana, log_ana = run_cli(ana_args)
        logs.append(log_ana)
        return ok_ana, "\n\n".join(logs)

    clean_tag = cleaned_target.lstrip("#").strip()
    ok_fetch, log_fetch = run_cli(
        ["fetch-x", "--hashtag", clean_tag, "--max", str(max_items)]
    )
    logs.append(log_fetch)
    if not ok_fetch:
        return False, "\n\n".join(logs)

    raw_file = RAW_DATA_DIR / f"x_{safe_filename_tag(clean_tag)}.json"
    ana_args = ["analyze", "--input", str(raw_file)]
    if resolve_x_source().resolved == "sample":
        ana_args.append("--allow-sample")
    ok_ana, log_ana = run_cli(ana_args)
    logs.append(log_ana)
    return ok_ana, "\n\n".join(logs)


def run_batch_scan(
    items: Sequence[T],
    *,
    initial_text: str,
    progress_label_fn: Callable[[int, int, T], str],
    log_title_fn: Callable[[T, bool], str],
    execute_fn: Callable[[T], tuple[bool, str]],
    on_success_fn: Callable[[T], None] | None = None,
    all_ok_msg_fn: Callable[[int, int], str],
    partial_msg_fn: Callable[[int, int], str],
    expander_label: str = "Ausgabeprotokoll anzeigen",
) -> None:
    """Execute a multi-target live scan with unified Streamlit progress bar, cache reset, and log viewer."""
    total = len(items)
    progress = st.progress(0.0, text=initial_text)
    logs: list[str] = []
    success_cnt = 0

    for idx, item in enumerate(items, start=1):
        progress.progress((idx - 1) / total, text=progress_label_fn(idx, total, item))
        ok, log_out = execute_fn(item)
        logs.append(f"=== {log_title_fn(item, ok)} ===\n{log_out}")
        if ok:
            success_cnt += 1
            if on_success_fn is not None:
                on_success_fn(item)
        progress.progress(idx / total)

    clear_all_dashboard_caches()
    if success_cnt == total:
        st.success(all_ok_msg_fn(success_cnt, total))
    else:
        st.warning(partial_msg_fn(success_cnt, total))
    with st.expander(expander_label):
        st.code("\n\n".join(logs), language="text")
