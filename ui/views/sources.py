"""Workspace 5: Live Scans, Persistent Watchlist, ML Recalibration & Database Danger Zone."""

from __future__ import annotations

import html
from typing import Any

import streamlit as st

from collectors.reddit_source import parse_reddit_target
from collectors.youtube_source import parse_youtube_target
from ui.access import is_write_locked, render_locked_notice
from ui.cache import clear_all_dashboard_caches, clear_watchlist_cache, get_db_client
from ui.dashboard_data import (
    ACTIVE_LEARNING_MIN_PER_CLASS,
    clean_watchlist_display,
    format_dt_short,
    parse_hashtag_list,
)
from ui.pipeline_runner import (
    render_reddit_source_status,
    render_x_source_status,
    run_batch_scan,
    run_cli,
    run_live_pipeline,
)
from ui.sidebar import DashboardData
from ui.theme import (
    render_empty_state,
    render_header_bar,
    render_html,
    render_platform_tag,
    render_section_header,
)

YT_MAX_VIDEOS_LIMIT = 50
YT_MAX_COMMENTS_LIMIT = 1000
X_MAX_TWEETS_LIMIT = 500
REDDIT_MAX_COMMENTS_LIMIT = 1000
REDDIT_MAX_POSTS_LIMIT = 25


def _render_youtube_scan_card() -> None:
    """Render the YouTube channel/video resolver, watchlist saver, and multi-video scan card."""
    with st.container(border=True):
        st.markdown("#### YouTube-Kanal & Video-Auswahl")
        yt_target_input = st.text_input(
            "Kanal-Handle, Kanal-URL, Channel-ID oder Video-URL",
            placeholder="z. B. @Kanalname, youtube.com/@Kanalname, UC... oder Video-ID",
            key="yt_target_input",
        )
        videos_col, comments_col = st.columns(2)
        with videos_col:
            yt_max_videos = int(
                st.number_input(
                    "Max. Videos prüfen",
                    min_value=1,
                    max_value=YT_MAX_VIDEOS_LIMIT,
                    value=5,
                    step=1,
                    key="yt_max_videos",
                )
            )
        with comments_col:
            yt_max_comments = int(
                st.number_input(
                    "Max. Kommentare / Video",
                    min_value=10,
                    max_value=YT_MAX_COMMENTS_LIMIT,
                    value=100,
                    step=50,
                    key="yt_max_comments",
                )
            )

        yt_exclude_shorts = st.checkbox(
            "Shorts ausblenden (nur reguläre Videos > 3 Min.)",
            value=True,
            key="yt_exclude_shorts",
        )

        check_btn_col, save_btn_col = st.columns(2)
        with check_btn_col:
            check_yt_clicked = st.button("Kanal / Videos prüfen", width="stretch", type="primary")
        with save_btn_col:
            save_yt_watchlist = st.button("Zur Watchlist speichern", width="stretch", key="save_yt_wl")

        if check_yt_clicked:
            if not yt_target_input.strip():
                st.warning("Bitte gib ein YouTube-Handle, eine Kanal-URL, Channel-ID oder Video-URL ein.")
            else:
                try:
                    from collectors.youtube_collector import resolve_youtube_target

                    with st.spinner("Löse YouTube-Ziel über YouTube Data API v3 auf..."):
                        resolved = resolve_youtube_target(
                            target=yt_target_input.strip(),
                            max_videos=yt_max_videos,
                            exclude_shorts=yt_exclude_shorts,
                        )
                    st.session_state["yt_resolved_videos"] = resolved
                    st.session_state["yt_resolved_target"] = yt_target_input.strip()
                    for video in resolved:
                        st.session_state[f"yt_vid_cb_{video['video_id']}"] = True
                    if not resolved:
                        st.warning("Keine passenden Videos für dieses Ziel gefunden.")
                except Exception as exc:
                    st.error(f"Auflösung fehlgeschlagen: {exc}")

        if save_yt_watchlist:
            raw_yt = yt_target_input.strip()
            if not raw_yt:
                st.warning("Bitte gib zuerst einen YouTube-Kanal oder ein Ziel ein.")
            else:
                try:
                    parse_youtube_target(raw_yt)
                    resolved_cache = st.session_state.get("yt_resolved_videos") or []
                    clean_lbl, _ = clean_watchlist_display("youtube", raw_yt)
                    display_label = (
                        resolved_cache[0].get("channel_title")
                        if resolved_cache and st.session_state.get("yt_resolved_target") == raw_yt
                        else clean_lbl
                    )
                    db = get_db_client()
                    db.add_watchlist_item(
                        platform="youtube",
                        target_value=raw_yt,
                        display_label=display_label or clean_lbl,
                        config={
                            "max_videos": yt_max_videos,
                            "max_items": yt_max_comments,
                            "exclude_shorts": yt_exclude_shorts,
                        },
                        is_active=True,
                    )
                    clear_watchlist_cache()
                    st.success(f"YouTube-Ziel `{clean_lbl}` wurde zur Watchlist hinzugefügt.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Watchlist-Speicherung fehlgeschlagen: {exc}")

        resolved_videos: list[dict[str, Any]] = st.session_state.get("yt_resolved_videos") or []
        if resolved_videos:
            _render_resolved_youtube_videos(resolved_videos, yt_max_comments)


def _render_resolved_youtube_videos(
    resolved_videos: list[dict[str, Any]],
    yt_max_comments: int,
) -> None:
    """Render checkbox selection and live batch scan button for resolved YouTube videos."""
    ch_name = resolved_videos[0].get("channel_title") or st.session_state.get("yt_resolved_target")
    st.markdown(f"**Gefundene Videos für `{ch_name}` ({len(resolved_videos)}):**")

    select_all_col, deselect_all_col = st.columns(2)
    with select_all_col:
        if st.button("Alle auswählen", width="stretch", key="yt_select_all"):
            for video in resolved_videos:
                st.session_state[f"yt_vid_cb_{video['video_id']}"] = True
            st.rerun()
    with deselect_all_col:
        if st.button("Auswahl aufheben", width="stretch", key="yt_deselect_all"):
            for video in resolved_videos:
                st.session_state[f"yt_vid_cb_{video['video_id']}"] = False
            st.rerun()

    selected_vids: list[dict[str, Any]] = []
    for video in resolved_videos:
        vid = str(video["video_id"])
        pub_short = format_dt_short(video.get("published_at"), empty="-")
        kind_badge = "[Short]" if video.get("is_short") else "[Video]"
        dur_txt = video.get("duration_label") or "-"
        cmt_cnt = video.get("comment_count")
        cmt_txt = f" · {cmt_cnt} Komm." if cmt_cnt is not None else ""
        label = f"{kind_badge} `{dur_txt}`{cmt_txt} · {video.get('title') or vid} · `{pub_short}`"
        if st.checkbox(label, value=True, key=f"yt_vid_cb_{vid}"):
            selected_vids.append(video)

    if st.button(
        f"Ausgewählte Videos abrufen & analysieren ({len(selected_vids)})",
        type="primary",
        width="stretch",
        disabled=not selected_vids,
    ):
        run_batch_scan(
            selected_vids,
            initial_text="Starte YouTube-Scan...",
            progress_label_fn=lambda i, total, v: f"Analysiere Video {i}/{total}: {v['video_id']}...",
            log_title_fn=lambda v, ok: f"YouTube {v['video_id']} ({'OK' if ok else 'FEHLER'})",
            execute_fn=lambda v: run_live_pipeline(
                platform="youtube", target=str(v["video_id"]), max_items=yt_max_comments
            ),
            all_ok_msg_fn=lambda ok_n, total: f"{ok_n}/{total} Video(s) erfolgreich analysiert & in Neon gespeichert.",
            partial_msg_fn=lambda ok_n, total: f"{ok_n}/{total} Video(s) erfolgreich analysiert.",
        )


def _render_x_scan_card() -> None:
    """Render the X hashtag live scan & watchlist card."""
    with st.container(border=True):
        st.markdown("#### X-Hashtag-Auswahl")
        x_tags_input = st.text_input(
            "Ein oder mehrere kommagetrennte Hashtags",
            placeholder="z. B. #Thema1, #Thema2",
            key="x_tags_input",
        )
        x_max_tweets = int(
            st.number_input(
                "Max. Tweets pro Hashtag",
                min_value=10,
                max_value=X_MAX_TWEETS_LIMIT,
                value=50,
                step=25,
                key="x_max_tweets",
            )
        )
        # X data source status (same height as the YouTube Shorts checkbox row so both primary buttons align)
        render_html(render_x_source_status())

        run_col, save_col = st.columns(2)
        with run_col:
            run_x_now = st.button("Sofort analysieren", width="stretch", type="primary")
        with save_col:
            save_x_watchlist = st.button("Zur Watchlist hinzufügen", width="stretch", key="save_x_wl")

        if run_x_now:
            tags = parse_hashtag_list(x_tags_input)
            if not tags:
                st.warning("Bitte gib mindestens einen gültigen Hashtag ein.")
            else:
                run_batch_scan(
                    tags,
                    initial_text="Starte X-Hashtag-Analyse...",
                    progress_label_fn=lambda i, total, tag: f"Analysiere #{tag} ({i}/{total})...",
                    log_title_fn=lambda tag, ok: f"X #{tag} ({'OK' if ok else 'FEHLER'})",
                    execute_fn=lambda tag: run_live_pipeline(platform="x", target=tag, max_items=x_max_tweets),
                    all_ok_msg_fn=lambda ok_n, total: f"{ok_n}/{total} Hashtag(s) erfolgreich analysiert & in Neon gespeichert.",
                    partial_msg_fn=lambda ok_n, total: f"{ok_n}/{total} Hashtag(s) erfolgreich analysiert.",
                )

        if save_x_watchlist:
            tags = parse_hashtag_list(x_tags_input)
            if not tags:
                st.warning("Bitte gib mindestens einen Hashtag ein.")
            else:
                try:
                    db = get_db_client()
                    for tag in tags:
                        db.add_watchlist_item(
                            platform="x",
                            target_value=f"#{tag}",
                            display_label=f"#{tag}",
                            config={"max_items": x_max_tweets},
                            is_active=True,
                        )
                    clear_watchlist_cache()
                    st.success(f"{len(tags)} Hashtag(s) zur Watchlist hinzugefügt.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Watchlist-Speicherung fehlgeschlagen: {exc}")


def _render_reddit_scan_card() -> None:
    """Render the Reddit subreddit/thread live scan & watchlist card."""
    with st.container(border=True):
        st.markdown("#### Reddit-Subreddit & Thread")
        rd_target_input = st.text_input(
            "Subreddit(s) oder Thread-URL (kommagetrennt)",
            placeholder="z. B. r/Subreddit oder Thread-URL",
            key="rd_target_input",
        )
        comments_col, posts_col = st.columns(2)
        with comments_col:
            rd_max_comments = int(
                st.number_input(
                    "Max. Kommentare",
                    min_value=10,
                    max_value=REDDIT_MAX_COMMENTS_LIMIT,
                    value=50,
                    step=50,
                    key="rd_max_comments",
                )
            )
        with posts_col:
            rd_max_posts = int(
                st.number_input(
                    "Threads/Subreddit",
                    min_value=1,
                    max_value=REDDIT_MAX_POSTS_LIMIT,
                    value=3,
                    step=1,
                    key="rd_max_posts",
                )
            )
        render_html(render_reddit_source_status())

        run_col, save_col = st.columns(2)
        with run_col:
            run_rd_now = st.button("Sofort analysieren", width="stretch", type="primary", key="run_rd_now")
        with save_col:
            save_rd_watchlist = st.button("Zur Watchlist hinzufügen", width="stretch", key="save_rd_wl")

        if run_rd_now:
            targets = [t.strip() for t in rd_target_input.split(",") if t.strip()]
            if not targets:
                st.warning("Bitte gib mindestens ein Subreddit (z. B. r/Subreddit) oder eine Thread-URL ein.")
            else:
                run_batch_scan(
                    targets,
                    initial_text="Starte Reddit-Analyse...",
                    progress_label_fn=lambda i, total, tgt: f"Analysiere {tgt} ({i}/{total})...",
                    log_title_fn=lambda tgt, ok: f"Reddit {tgt} ({'OK' if ok else 'FEHLER'})",
                    execute_fn=lambda tgt: run_live_pipeline(
                        platform="reddit",
                        target=tgt,
                        max_items=rd_max_comments,
                        max_videos=rd_max_posts,
                    ),
                    all_ok_msg_fn=lambda ok_n, total: f"{ok_n}/{total} Reddit-Ziel(e) erfolgreich analysiert & in Neon gespeichert.",
                    partial_msg_fn=lambda ok_n, total: f"{ok_n}/{total} Reddit-Ziel(e) erfolgreich analysiert.",
                )

        if save_rd_watchlist:
            targets = [t.strip() for t in rd_target_input.split(",") if t.strip()]
            if not targets:
                st.warning("Bitte gib mindestens ein Subreddit oder eine Thread-URL ein.")
            else:
                try:
                    db = get_db_client()
                    for tgt in targets:
                        kind, val = parse_reddit_target(tgt)
                        canon = f"r/{val}" if kind == "subreddit" else f"reddit_post:{val}"
                        db.add_watchlist_item(
                            platform="reddit",
                            target_value=canon,
                            display_label=canon,
                            config={"max_items": rd_max_comments, "max_posts": rd_max_posts},
                            is_active=True,
                        )
                    clear_watchlist_cache()
                    st.success(f"{len(targets)} Reddit-Ziel(e) zur Watchlist hinzugefügt.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Watchlist-Speicherung fehlgeschlagen: {exc}")


def _format_watchlist_config_summary(platform: str, cfg: dict[str, Any]) -> str:
    """Format a watchlist item's scan configuration as a compact caption string."""
    cfg_parts: list[str] = []
    if platform == "youtube":
        cfg_parts.append(f"Videos: {cfg.get('max_videos', 3)}")
        if cfg.get("exclude_shorts"):
            cfg_parts.append("Ohne Shorts")
    elif platform == "reddit":
        cfg_parts.append(f"Threads: {cfg.get('max_posts', 3)}")
    cfg_parts.append(f"Max: {cfg.get('max_items', 100)}")
    return " · ".join(cfg_parts)


def _render_watchlist_row_actions(
    item: dict[str, Any],
    *,
    item_id: int,
    plat: str,
    cfg: dict[str, Any],
    clean_target_lbl: str,
) -> None:
    """Render single-scan and delete action buttons for one watchlist row."""
    run_one_col, del_one_col = st.columns([1.0, 1.35])
    with run_one_col:
        if st.button(
            "▶",
            key=f"wl_scan_one_{item_id}",
            help=f"{clean_target_lbl} jetzt einzeln scannen",
            width="stretch",
        ):
            with st.spinner(f"Scanne {clean_target_lbl}..."):
                ok, log_out = run_live_pipeline(
                    platform=plat,
                    target=str(item["target_value"]),
                    max_items=int(cfg.get("max_items", 100)),
                    max_videos=int(cfg.get("max_posts" if plat == "reddit" else "max_videos", 3)),
                    exclude_shorts=bool(cfg.get("exclude_shorts", False)),
                )
            if ok:
                get_db_client().update_watchlist_last_scanned(item_id)
                clear_all_dashboard_caches()
                st.success(f"`{clean_target_lbl}` erfolgreich gescannt.")
            else:
                st.error(f"Scan für `{clean_target_lbl}` fehlgeschlagen.")
            with st.expander("Scan-Protokoll"):
                st.code(log_out, language="text")
    with del_one_col:
        if st.button(
            "🗑",
            key=f"wl_del_{item_id}",
            help=f"{clean_target_lbl} aus Watchlist löschen",
            width="stretch",
        ):
            get_db_client().delete_watchlist_item(item_id)
            clear_watchlist_cache()
            st.rerun()


def _render_watchlist_row(item: dict[str, Any]) -> None:
    """Render one persistent Watchlist entry row with toggle, single-scan, and delete buttons."""
    item_id = int(item["id"])
    plat = str(item["platform"])
    is_active = bool(item.get("is_active", True))
    cfg = item.get("config") or {}
    clean_target_lbl, target_url = clean_watchlist_display(
        plat, str(item.get("target_value") or ""), item.get("display_label")
    )

    plat_col, target_col, cfg_col, scanned_col, status_col, actions_col = st.columns(
        [0.9, 2.3, 2.0, 1.9, 1.35, 1.45]
    )
    with plat_col:
        render_html(render_platform_tag(plat))
    with target_col:
        if target_url and plat in ("youtube", "reddit"):
            render_html(
                f'<a class="bd-ev-link mono" style="font-size:0.86rem;" href="{html.escape(target_url, quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(clean_target_lbl)} ↗</a>'
            )
        else:
            render_html(
                f'<span class="mono" style="font-weight:600; color:#F8FAFC;">{html.escape(clean_target_lbl)}</span>'
            )
    with cfg_col:
        st.caption(_format_watchlist_config_summary(plat, cfg))
    with scanned_col:
        scanned_val = item.get("last_scanned_at")
        if scanned_val:
            st.markdown(
                f"<span class='mono' style='font-size:0.80rem; color:#CBD5E1;'>{format_dt_short(scanned_val)}</span>",
                unsafe_allow_html=True,
            )
        else:
            render_html('<span class="bd-muted-ts">Noch nie</span>')
    with status_col:
        new_active = st.toggle(
            "Aktiv" if is_active else "Pausiert",
            value=is_active,
            key=f"wl_toggle_sw_{item_id}",
        )
        if new_active != is_active:
            get_db_client().toggle_watchlist_item(item_id, is_active=new_active)
            clear_watchlist_cache()
            st.rerun()
    with actions_col:
        _render_watchlist_row_actions(
            item,
            item_id=item_id,
            plat=plat,
            cfg=cfg,
            clean_target_lbl=clean_target_lbl,
        )


def _render_watchlist_section(data: DashboardData) -> None:
    """Render the persistent Watchlist management table and batch scan-all trigger."""
    active_items = [w for w in data.watchlist_items if w.get("is_active")]
    render_section_header(
        "Gespeicherte Watchlist",
        subtitle="Dauerhaft gespeicherte YouTube-Kanäle, X-Hashtags und Reddit-Subreddits für wiederkehrende oder gezielte Einzel-Scans.",
        badge=f"{len(active_items)} aktiv / {len(data.watchlist_items)} gesamt",
    )
    _, scan_all_col = st.columns([3.5, 2.0])
    with scan_all_col:
        scan_all_clicked = st.button(
            f"Alle aktiven Ziele jetzt scannen ({len(active_items)})",
            type="primary",
            width="stretch",
            disabled=not active_items,
        )

    if scan_all_clicked and active_items:
        def _exec_watchlist_item(item: dict[str, Any]) -> tuple[bool, str]:
            plat = str(item["platform"])
            cfg = item.get("config") or {}
            return run_live_pipeline(
                platform=plat,
                target=str(item["target_value"]),
                max_items=int(cfg.get("max_items", 100)),
                max_videos=int(cfg.get("max_posts" if plat == "reddit" else "max_videos", 3)),
                exclude_shorts=bool(cfg.get("exclude_shorts", False)),
            )

        def _mark_scanned(item: dict[str, Any]) -> None:
            get_db_client().update_watchlist_last_scanned(int(item["id"]))

        run_batch_scan(
            active_items,
            initial_text="Starte Watchlist-Durchlauf...",
            progress_label_fn=lambda i, total, item: f"Scanne {i}/{total}: [{item['platform']}] {item['target_value']}...",
            log_title_fn=lambda item, ok: f"[{item['platform']}] {item['target_value']} ({'OK' if ok else 'FEHLER'})",
            execute_fn=_exec_watchlist_item,
            on_success_fn=_mark_scanned,
            all_ok_msg_fn=lambda ok_n, _total: f"Alle {ok_n} aktiven Watchlist-Ziele erfolgreich gescannt.",
            partial_msg_fn=lambda ok_n, total: f"{ok_n}/{total} Watchlist-Ziele erfolgreich gescannt.",
            expander_label="Watchlist-Scan-Protokoll anzeigen",
        )

    if not data.watchlist_items:
        render_empty_state(
            title="Watchlist ist leer",
            subtitle="Füge oben einen YouTube-Kanal, ein Reddit-Subreddit oder einen X-Hashtag zur dauerhaften Watchlist hinzu.",
        )
        return

    hdr_plat, hdr_target, hdr_cfg, hdr_scan, hdr_status, hdr_actions = st.columns(
        [0.9, 2.3, 2.0, 1.9, 1.35, 1.45]
    )
    hdr_plat.markdown("**Plattform**")
    hdr_target.markdown("**Ziel**")
    hdr_cfg.markdown("**Konfiguration**")
    hdr_scan.markdown("**Letzter Scan**")
    hdr_status.markdown("**Status**")
    hdr_actions.markdown("**Aktionen**")

    for item in data.watchlist_items:
        _render_watchlist_row(item)


def _render_ml_calibration_section(data: DashboardData) -> None:
    """Render the ML Calibration & Active Learning status card and recalibrate trigger."""
    n_bot_lbl = sum(1 for v in data.account_labels.values() if str(v.get("label") or "").lower() == "bot")
    n_hum_lbl = sum(1 for v in data.account_labels.values() if str(v.get("label") or "").lower() == "human")
    al_ready = n_bot_lbl >= ACTIVE_LEARNING_MIN_PER_CLASS and n_hum_lbl >= ACTIVE_LEARNING_MIN_PER_CLASS
    calibrated_cnt = sum(
        1
        for a in data.accounts
        if ((a.get("indicators") or {}).get("ml_calibrator") or {}).get("anomaly_score") is not None
    )
    anomaly_cnt = sum(
        1
        for a in data.accounts
        if ((a.get("indicators") or {}).get("ml_calibrator") or {}).get("is_anomaly")
    )
    render_section_header(
        "ML-Kalibrierung & Active Learning",
        subtitle="Rekalibriert Entropie, 24h-Schlafphasen, zielübergreifende Ko-Aktivität, IsolationForest-Anomalien und Active-Learning-Gewichte direkt über den Neon-Bestand (ohne MiniLM-Neuladen).",
        badge=(
            "Active Learning AKTIV"
            if al_ready
            else f"Labels: {n_bot_lbl}/{ACTIVE_LEARNING_MIN_PER_CLASS} Bot · {n_hum_lbl}/{ACTIVE_LEARNING_MIN_PER_CLASS} Mensch"
        ),
    )
    with st.container(border=True):
        status_col, scope_col, trigger_col = st.columns([2.4, 1.5, 2.0])
        with status_col:
            status_pill = (
                '<span class="bd-sev bd-sev-safe">ACTIVE LEARNING AKTIV</span>'
                if al_ready
                else f'<span class="bd-sev bd-sev-warn">SAMMELT LABELS (AB {ACTIVE_LEARNING_MIN_PER_CLASS}/{ACTIVE_LEARNING_MIN_PER_CLASS})</span>'
            )
            render_html(
                f"""
                <div style="display:flex; flex-direction:column; gap:0.3rem;">
                    <div>{status_pill}</div>
                    <div style="font-size:0.82rem; color:#CBD5E1;">
                        Verifizierte Analyst-Labels: <b>{n_bot_lbl} Bot</b> · <b>{n_hum_lbl} Mensch</b><br>
                        IsolationForest kalibriert: <b>{calibrated_cnt}/{len(data.accounts)}</b> Accounts ({anomaly_cnt} Ausreißer)
                    </div>
                    <div style="font-size:0.75rem; color:#94A3B8;">
                        Bewerte Accounts im Bereich <i>Ermittlung → Dossier</i> als Bot oder Mensch und starte anschließend die Rekalibrierung.
                    </div>
                </div>
                """
            )
        with scope_col:
            recal_plat = st.selectbox(
                "Plattform-Umfang",
                options=["Alle Plattformen", "youtube", "x", "reddit"],
                index=0,
                key="ml_recal_platform",
            )
            recal_with_nlp = st.checkbox(
                "Inkl. globalem NLP-Clustering",
                value=False,
                key="ml_recal_with_nlp",
                help="Berechnet zusätzlich MiniLM-Narrativ-Cluster & Schlüsselbegriffe über den gesamten Bestand (dauert länger).",
            )
        with trigger_col:
            st.markdown("<div style='height: 26px;'></div>", unsafe_allow_html=True)
            if st.button(
                "Neon-Bestand neu kalibrieren",
                type="primary",
                width="stretch",
                disabled=not bool(data.accounts),
                key="btn_run_recalibrate",
            ):
                cli_args = ["recalibrate"]
                if recal_plat and recal_plat != "Alle Plattformen":
                    cli_args.extend(["--platform", str(recal_plat)])
                if recal_with_nlp:
                    cli_args.append("--with-nlp")
                with st.spinner(
                    "Kalibriere Metadaten-Backfill, Copy-Paste, Ko-Aktivität, IsolationForest & Active Learning in Neon..."
                ):
                    ok_rec, log_rec = run_cli(cli_args)
                clear_all_dashboard_caches()
                if ok_rec:
                    st.success("Neon-Bestand erfolgreich neu kalibriert!")
                else:
                    st.error("Rekalibrierung fehlgeschlagen — Details im Protokoll.")
                with st.expander("Rekalibrierungs-Protokoll", expanded=not ok_rec):
                    st.code(log_rec, language="text")


def _render_danger_zone(data: DashboardData) -> None:
    """Render the collapsed Neon database reset / single-target deletion expander."""
    st.markdown("<div style='height: 0.75rem;'></div>", unsafe_allow_html=True)
    with st.expander("Danger Zone — Neon-Datenbank zurücksetzen", expanded=False):
        render_html(
            """
            <div class="bd-danger-box">
                <div style="font-weight:700; color:#FCA5A5; font-size:0.95rem; margin-bottom:0.28rem;">
                    Unwiderrufliche Bereinigung der Neon-Datenbank
                </div>
                <div style="font-size:0.83rem; color:#CBD5E1;">
                    Gelöschte Analysedaten (Accounts, Posts, Kampagnen sowie lokale JSON-Dateien unter
                    <code>data/raw/</code>) können nicht wiederhergestellt werden. Aktiviere zur Sicherheit zuerst die Bestätigung.
                </div>
            </div>
            """
        )

        confirm_clear = st.checkbox(
            "Ja, Analysedaten unwiderruflich löschen",
            value=False,
            key="confirm_clear_db_checkbox",
        )

        keep_wl_col, full_reset_col = st.columns(2)
        with keep_wl_col:
            if st.button(
                "Datenbank-Reset (Analysedaten leeren, Watchlist behalten)",
                width="stretch",
                disabled=not confirm_clear,
                key="btn_clear_analysis_keep_wl",
            ):
                res = get_db_client().clear_analysis_data(keep_watchlist=True, clear_raw_files=True)
                clear_all_dashboard_caches()
                st.session_state.pop("yt_resolved_videos", None)
                st.success(
                    f"Bereinigt: {res['accounts']} Accounts, {res['posts']} Posts, "
                    f"{res['campaigns']} Kampagnen, {res['raw_files']} Rohdateien (Watchlist behalten)."
                )
                st.rerun()

        with full_reset_col:
            if st.button(
                "Kompletten Reset durchführen (inkl. Watchlist)",
                type="primary",
                width="stretch",
                disabled=not confirm_clear,
                key="btn_clear_all_incl_wl",
            ):
                res = get_db_client().clear_analysis_data(keep_watchlist=False, clear_raw_files=True)
                clear_all_dashboard_caches()
                st.session_state.pop("yt_resolved_videos", None)
                st.success(
                    f"Kompletter Reset: {res['accounts']} Accounts, {res['posts']} Posts, "
                    f"{res['campaigns']} Kampagnen, {res['watchlist']} Watchlist-Einträge gelöscht."
                )
                st.rerun()

        if data.context_labels:
            target_select_col, target_delete_col = st.columns([3.5, 1.5])
            with target_select_col:
                del_ctx = str(
                    st.selectbox(
                        "Oder einzelnes Ziel (Video / Post / Subreddit / Hashtag) gezielt entfernen",
                        options=sorted(data.context_labels.keys()),
                        format_func=lambda c: data.context_labels.get(c, c),
                        key="delete_single_target_select",
                    )
                    or ""
                )
            with target_delete_col:
                st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                if st.button(
                    "Ausgewähltes Ziel löschen",
                    width="stretch",
                    disabled=not confirm_clear or not del_ctx,
                    key="btn_delete_single_target",
                ) and del_ctx:
                    res = get_db_client().delete_target_data(del_ctx, clear_raw_file=True)
                    clear_all_dashboard_caches()
                    st.success(
                        f"Ziel `{del_ctx}` entfernt ({res['posts']} Posts, {res['campaigns']} Kampagnen, "
                        f"{res['accounts']} verwaiste Accounts)."
                    )
                    st.rerun()


def render_sources_workspace(
    data: DashboardData,
    *,
    embedded: bool = False,
) -> None:
    """Render Live Scans, Watchlist, ML Recalibration, and Danger Zone (standalone or embedded)."""
    active_wl_count = sum(1 for w in data.watchlist_items if w.get("is_active"))
    if not embedded:
        render_header_bar(
            title="Scans & Watchlist",
            subtitle="YouTube-Kanäle, X-Hashtags oder Reddit-Subreddits scannen, gespeicherte Watchlist steuern und Neon-Datenbank verwalten.",
            context_pills=[
                f"Watchlist: {len(data.watchlist_items)} ({active_wl_count} aktiv)",
                f"Neon: {len(data.accounts)} Acc / {len(data.posts)} Posts",
            ],
            show_logo=False,
        )

    if is_write_locked():
        render_locked_notice()
        render_section_header(
            "Gespeicherte Watchlist",
            subtitle="Ziele, die automatisch per GitHub Actions gescannt werden (nur Ansicht).",
            badge=f"{active_wl_count} aktiv / {len(data.watchlist_items)} gesamt",
        )
        if not data.watchlist_items:
            st.caption("Watchlist ist leer.")
        for item in data.watchlist_items:
            label, url = clean_watchlist_display(
                str(item.get("platform", "")), str(item.get("target_value", "")), item.get("display_label")
            )
            status = "aktiv" if item.get("is_active") else "pausiert"
            last = format_dt_short(item.get("last_scanned_at")) if item.get("last_scanned_at") else "—"
            name = f"[{label}]({url})" if url else label
            st.markdown(f"- **{item.get('platform', '')}** · {name} · {status} · zuletzt gescannt: {last}")
        return

    render_section_header(
        "Neuer Scan — YouTube, X & Reddit",
        subtitle="Neue Ziele prüfen, sofort analysieren oder dauerhaft in der Watchlist hinterlegen (Duplikate werden automatisch per Upsert verhindert).",
        badge="Dedupliziert",
    )

    yt_col, x_col, rd_col = st.columns(3)
    with yt_col:
        _render_youtube_scan_card()
    with x_col:
        _render_x_scan_card()
    with rd_col:
        _render_reddit_scan_card()

    _render_watchlist_section(data)
    _render_ml_calibration_section(data)
    _render_danger_zone(data)
