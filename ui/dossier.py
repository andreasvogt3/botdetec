"""Explainable-AI Account Dossier renderer for the Investigation workspace."""

from __future__ import annotations

import html
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import quote

import pandas as pd
import plotly.express as px
import streamlit as st

from core.constants import METHODOLOGY_DISCLAIMER, normalize_bot_type
from core.text import parse_iso_datetime
from ui.access import (
    format_public_handle,
    is_privacy_mode,
    is_write_locked,
    redact_post_text,
    sanitize_profile_metadata,
)
from ui.cache import clear_labels_cache, get_db_client
from ui.dashboard_data import (
    ACTIVE_LEARNING_MIN_PER_CLASS,
    extract_context_label,
    extract_post_url,
    format_dt_short,
    humanize_signal,
)
from ui.geo import extract_account_country
from ui.theme import (
    PALETTE,
    PLOTLY_CONFIG,
    apply_plotly_theme,
    render_html,
    render_kpi_cards,
    render_platform_tag,
    render_section_header,
    render_severity_pill,
    risk_color,
)

_REDDIT_USER_PREFIX_RE = re.compile(r"^u/", re.IGNORECASE)


def _build_profile_url(plat: str, handle_str: str, acc: Mapping[str, Any]) -> str | None:
    """Derive a direct external profile URL for Reddit, X, or YouTube accounts."""
    if plat == "reddit":
        uname = _REDDIT_USER_PREFIX_RE.sub("", handle_str.strip())
        if uname and uname not in ("[deleted]", "AutoModerator"):
            return f"https://www.reddit.com/u/{quote(uname, safe='')}"
    elif plat == "x":
        uname = handle_str.lstrip("@").strip()
        if uname:
            return f"https://x.com/{quote(uname, safe='')}"
    elif plat == "youtube":
        plat_uid = str(acc.get("platform_account_id") or "").strip()
        if handle_str.startswith("@"):
            return f"https://www.youtube.com/{quote(handle_str, safe='@')}"
        if plat_uid.startswith("UC"):
            return f"https://www.youtube.com/channel/{quote(plat_uid, safe='')}"
    return None


def _render_dossier_header(
    acc: Mapping[str, Any],
    *,
    aid: str,
    plat: str,
    handle_str: str,
    score: float,
    profile_meta: Mapping[str, Any],
    current_label: str,
) -> None:
    """Render the top dossier header panel with handle, geo badge, analyst pill, and profile link."""
    iso2, _, country_name = extract_account_country(acc)
    if iso2:
        country_badge = f'<span class="bd-geo-badge">{html.escape(f"{country_name} ({iso2})")}</span>'
    elif plat == "reddit":
        country_badge = (
            '<span class="bd-geo-badge">Subreddit-Mod</span>'
            if profile_meta.get("is_mod")
            else '<span class="bd-geo-badge">Reddit (kein Länderfeld)</span>'
        )
    else:
        country_badge = '<span class="bd-geo-badge">Land: Unbekannt</span>'

    if current_label == "bot":
        analyst_pill = '<span class="bd-sev bd-sev-crit">ANALYST: BOT</span>'
    elif current_label == "human":
        analyst_pill = '<span class="bd-sev bd-sev-safe">ANALYST: MENSCH</span>'
    else:
        analyst_pill = ""

    privacy = is_privacy_mode()
    display_handle = format_public_handle(aid, handle_str, plat, privacy_mode=privacy)
    profile_url = None if privacy else _build_profile_url(plat, handle_str, acc)
    profile_link_html = (
        f' · <a class="bd-ev-link" href="{html.escape(profile_url, quote=True)}" target="_blank" rel="noopener noreferrer">Profil öffnen ↗</a>'
        if profile_url
        else ""
    )
    created_fmt = format_dt_short(acc.get("account_created_at"), empty="-")
    display_name_str = "" if privacy else str(acc.get("display_name") or "")
    display_name_html = (
        f'<span style="color:#94A3B8;">{html.escape(display_name_str)}</span>'
        if display_name_str and display_name_str != display_handle
        else ""
    )
    meta_line_html = (
        f"Datenschutz-Modus (Pseudonym) · Aktiv seit: {html.escape(created_fmt)}"
        if privacy
        else f"ID: {html.escape(aid)} · Aktiv seit: {html.escape(created_fmt)}{profile_link_html}"
    )

    render_html(
        f"""
        <div class="bd-panel" style="margin-top: 0.45rem;">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.65rem;">
                <div>
                    <div style="display:flex; align-items:center; flex-wrap:wrap; gap:0.5rem;">
                        {render_platform_tag(plat)}
                        <span class="mono" style="font-size:1.15rem; font-weight:700; color:#F8FAFC;">
                            {html.escape(display_handle)}
                        </span>
                        {display_name_html}
                        {country_badge}
                        {analyst_pill}
                    </div>
                    <div class="mono" style="font-size:0.75rem; color:#94A3B8; margin-top:0.28rem;">
                        {meta_line_html}
                    </div>
                </div>
                <div style="display:flex; align-items:center; gap:0.55rem;">
                    {render_severity_pill(score)}
                    <span style="color:#CBD5E1; font-weight:600; font-size:0.88rem;">{html.escape(normalize_bot_type(acc.get('bot_type')))}</span>
                </div>
            </div>
        </div>
        """
    )
    st.caption(METHODOLOGY_DISCLAIMER)


def _render_dossier_kpis(
    acc: Mapping[str, Any],
    *,
    plat: str,
    score: float,
    ind: Mapping[str, Any],
    profile_meta: Mapping[str, Any],
) -> None:
    """Render the 4-card KPI strip tailored to X, Reddit, or YouTube profile metrics."""
    age_val = acc.get("account_age_days")
    if plat == "x":
        extra_kpis = [
            {
                "label": "Follower / Following",
                "value": f"{acc.get('followers_count') or 0} / {acc.get('following_count') or 0}",
                "sub": "X-Netzwerkverhältnis",
                "accent": PALETTE["cyan"],
            },
            {
                "label": "Tweets / Default-Avatar",
                "value": f"{acc.get('media_count') or 0} / {'Ja' if acc.get('is_default_avatar') else 'Nein'}",
                "sub": "Profilstatus",
                "accent": PALETTE["warning"] if acc.get("is_default_avatar") else PALETTE["safe"],
            },
        ]
    elif plat == "reddit":
        total_k = profile_meta.get("total_karma", acc.get("followers_count"))
        link_k = profile_meta.get("link_karma")
        comm_k = profile_meta.get("comment_karma")
        karma_val = f"{int(total_k):,}".replace(",", ".") if total_k is not None else "-"
        karma_sub = (
            f"Link: {link_k} · Komm.: {comm_k}"
            if (link_k is not None or comm_k is not None)
            else "Kein Archiv-Karma hinterlegt"
        )
        num_p = profile_meta.get("num_posts")
        num_c = profile_meta.get("num_comments")
        has_archive_counts = num_p is not None or num_c is not None
        hist_val = f"{num_p or 0} / {num_c or 0}" if has_archive_counts else ("Ja" if acc.get("is_default_avatar") else "Nein")
        hist_sub = "Archiv: Posts / Kommentare" if has_archive_counts else "Default-Snoo-Avatar"
        extra_kpis = [
            {"label": "Reddit-Karma", "value": karma_val, "sub": karma_sub, "accent": PALETTE["cyan"]},
            {
                "label": "Archiv-Aktivität" if has_archive_counts else "Default-Avatar",
                "value": hist_val,
                "sub": hist_sub,
                "accent": PALETTE["warning"] if acc.get("is_default_avatar") else PALETTE["safe"],
            },
        ]
    else:
        subs_str = "Versteckt" if acc.get("hidden_subscribers") else str(acc.get("followers_count") or 0)
        extra_kpis = [
            {"label": "Abonnenten", "value": subs_str, "sub": "YouTube-Kanal", "accent": PALETTE["cyan"]},
            {
                "label": "Eigene Videos",
                "value": str(acc.get("media_count") if acc.get("media_count") is not None else "-"),
                "sub": "Uploads auf Kanal",
                "accent": PALETTE["primary"],
            },
        ]

    render_kpi_cards(
        [
            {
                "label": "Bot-Score",
                "value": f"{score:.1f}",
                "sub": f"Roh-Score: {float(ind.get('raw_score') or score):.1f}",
                "accent": risk_color(score),
            },
            {
                "label": "Account-Alter",
                "value": f"{age_val:.1f}d" if age_val is not None else "-",
                "sub": f"Starke Signale: {int(ind.get('strong_signal_count') or 0)}",
                "accent": PALETTE["primary"],
            },
            *extra_kpis,
        ]
    )


def _render_telemetry_strip(
    ml_meta: Mapping[str, Any],
    beh_summary: Mapping[str, Any],
    total_bot_labels: int,
    total_human_labels: int,
) -> None:
    """Render the compact ML, entropy/sleep-gap, and cross-target co-activity strip."""
    anom_score = ml_meta.get("anomaly_score")
    anom_val = f"{float(anom_score):.1f} / 100" if anom_score is not None else "Noch nicht kalibriert"
    anom_color = (
        PALETTE["critical"]
        if ml_meta.get("is_anomaly")
        else ("#E2E8F0" if anom_score is not None else "#64748B")
    )
    anom_sub = (
        f"Ausreißer (Kohorte: {int(ml_meta.get('cohort_size') or 0)})"
        if ml_meta.get("is_anomaly")
        else (
            f"Unauffällig (Kohorte: {int(ml_meta.get('cohort_size') or 0)})"
            if anom_score is not None
            else "Unter «Scans & Watchlist» kalibrierbar"
        )
    )

    if ml_meta.get("active_learning_active") and ml_meta.get("ml_bot_probability") is not None:
        al_prob = float(ml_meta["ml_bot_probability"])
        al_weight = float(ml_meta.get("blend_weight") or 0.0)
        al_val = f"{al_prob:.1f}% Bot"
        al_color = risk_color(al_prob)
        top_factors = ml_meta.get("top_ml_factors") or []
        fac_txt = ", ".join(
            f"{f.get('label')} ({float(f.get('contribution') or 0):+.2f})" for f in top_factors[:2]
        )
        al_sub = f"Gewicht {al_weight:.0%}" + (f" · {fac_txt}" if fac_txt else "")
    else:
        al_val = (
            f"{total_bot_labels}/{ACTIVE_LEARNING_MIN_PER_CLASS} Bot · "
            f"{total_human_labels}/{ACTIVE_LEARNING_MIN_PER_CLASS} Mensch"
        )
        al_color = "#94A3B8"
        al_sub = f"Active Learning startet ab {ACTIVE_LEARNING_MIN_PER_CLASS} Bot & {ACTIVE_LEARNING_MIN_PER_CLASS} Mensch"

    h_ent = beh_summary.get("hourly_entropy")
    sleep_h = beh_summary.get("max_sleep_gap_hours")
    ent_val = f"{float(h_ent):.2f}" if h_ent is not None else "-"
    sleep_val = f"{int(sleep_h)}h" if sleep_h is not None else "-"
    ent_color = PALETTE["critical"] if beh_summary.get("no_sleep_window_24h") else "#E2E8F0"
    ent_sub = "24/7-Anomalie!" if beh_summary.get("no_sleep_window_24h") else "Stunden-Entropie & längste Pause"

    co_peers = int(beh_summary.get("coactivity_peer_count") or 0)
    co_targets = int(beh_summary.get("coactivity_shared_targets") or 0)
    cv_val = beh_summary.get("inter_arrival_cv")
    co_val = f"{co_peers} Peers ({co_targets} Ziele)" if co_peers > 0 else "Keine"
    co_color = (
        PALETTE["warning"]
        if (beh_summary.get("in_cross_target_coactivity") or beh_summary.get("regular_posting_cadence"))
        else "#E2E8F0"
    )
    co_sub = (
        f"Taktung CV: {float(cv_val):.2f}" + (" (Bot-Takt!)" if beh_summary.get("regular_posting_cadence") else "")
        if cv_val is not None
        else "Zielübergreifende Ko-Aktivität"
    )

    render_html(
        f"""
        <div class="bd-panel" style="padding: 0.72rem 1rem; margin-bottom: 0.75rem;">
            <div style="display:grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.75rem;">
                <div>
                    <div class="bd-mini-k">IsolationForest Anomalie</div>
                    <div class="mono" style="font-size:0.92rem; font-weight:700; color:{anom_color}; margin-top:0.15rem;">{html.escape(anom_val)}</div>
                    <div style="font-size:0.72rem; color:#94A3B8;">{html.escape(anom_sub)}</div>
                </div>
                <div>
                    <div class="bd-mini-k">Active Learning (ML)</div>
                    <div class="mono" style="font-size:0.92rem; font-weight:700; color:{al_color}; margin-top:0.15rem;">{html.escape(al_val)}</div>
                    <div style="font-size:0.72rem; color:#94A3B8; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;" title="{html.escape(al_sub)}">{html.escape(al_sub)}</div>
                </div>
                <div>
                    <div class="bd-mini-k">Entropie / Schlafpause</div>
                    <div class="mono" style="font-size:0.92rem; font-weight:700; color:{ent_color}; margin-top:0.15rem;">{html.escape(ent_val)} / {html.escape(sleep_val)}</div>
                    <div style="font-size:0.72rem; color:#94A3B8;">{html.escape(ent_sub)}</div>
                </div>
                <div>
                    <div class="bd-mini-k">Ko-Aktivität / Taktung</div>
                    <div class="mono" style="font-size:0.92rem; font-weight:700; color:{co_color}; margin-top:0.15rem;">{html.escape(co_val)}</div>
                    <div style="font-size:0.72rem; color:#94A3B8;">{html.escape(co_sub)}</div>
                </div>
            </div>
        </div>
        """
    )


def _render_analyst_feedback_bar(
    *,
    aid: str,
    plat: str,
    current_label: str,
    current_label_row: Mapping[str, Any] | None,
    total_bot_labels: int,
    total_human_labels: int,
) -> None:
    """Render the Human-in-the-Loop Bot/Human verification controls."""
    with st.container(border=True):
        info_col, bot_col, human_col, clear_col = st.columns([2.7, 1.25, 1.25, 1.1])
        with info_col:
            if current_label:
                lbl_ts = format_dt_short((current_label_row or {}).get("labeled_at"), empty="-")
                lbl_word = "BOT" if current_label == "bot" else "MENSCH"
                st.markdown(
                    f"**Human-in-the-Loop Bewertung:** Aktuell als **{lbl_word}** verifiziert (`{lbl_ts}`) · "
                    f"Bestand: `{total_bot_labels}` Bot / `{total_human_labels}` Mensch"
                )
            else:
                st.markdown(
                    f"**Human-in-the-Loop Bewertung:** Noch unbewertet · "
                    f"Bestand: `{total_bot_labels}/{ACTIVE_LEARNING_MIN_PER_CLASS}` Bot · "
                    f"`{total_human_labels}/{ACTIVE_LEARNING_MIN_PER_CLASS}` Mensch für Active Learning"
                )
        if is_write_locked():
            with bot_col:
                st.caption("🔒 Bewertung nur im Admin-Modus möglich")
            return
        with bot_col:
            if st.button(
                "Als Bot bestätigen",
                key=f"lbl_bot_{aid}",
                type="primary" if current_label != "bot" else "secondary",
                width="stretch",
            ):
                db = get_db_client()
                db.run_read_with_retry(
                    lambda: db.set_account_label(account_id=aid, platform=plat, label="bot")
                )
                clear_labels_cache()
                st.rerun()
        with human_col:
            if st.button(
                "Als Mensch markieren",
                key=f"lbl_hum_{aid}",
                type="secondary",
                width="stretch",
            ):
                db = get_db_client()
                db.run_read_with_retry(
                    lambda: db.set_account_label(account_id=aid, platform=plat, label="human")
                )
                clear_labels_cache()
                st.rerun()
        with clear_col:
            if st.button(
                "Label entfernen",
                key=f"lbl_del_{aid}",
                disabled=not bool(current_label),
                width="stretch",
            ):
                db = get_db_client()
                db.run_read_with_retry(lambda: db.delete_account_label(account_id=aid))
                clear_labels_cache()
                st.rerun()


def _render_xai_panel(
    ind: Mapping[str, Any],
    signals: Sequence[Mapping[str, Any]],
    reasons: Sequence[str],
    profile_meta: Mapping[str, Any],
) -> None:
    """Render the Explainable AI indicator breakdown chart, table, and raw JSON expander."""
    fp_cap = bool(ind.get("false_positive_cap_applied"))
    organic_damp = bool(ind.get("established_organic_dampening"))
    render_section_header(
        "Explainable AI — Indikator-Aufschlüsselung",
        subtitle=(
            f"False-Positive-Deckel: {'Aktiv' if fp_cap else 'Inaktiv'} · "
            f"Etablierter-Account-Dämpfung: {'Aktiv' if organic_damp else 'Inaktiv'}"
        ),
        badge=f"{len(signals)} Signale",
    )
    if signals:
        sig_df = pd.DataFrame(signals)
        sig_df["Signal"] = sig_df["name"].map(humanize_signal)
        sig_df["Typ"] = sig_df["strong"].map({True: "Stark", False: "Schwach"})
        has_multiple_types = sig_df["Typ"].nunique() > 1

        fig_sig = px.bar(
            sig_df,
            x="weight",
            y="Signal",
            color="Typ",
            orientation="h",
            text="weight",
            color_discrete_map={"Stark": PALETTE["critical"], "Schwach": "#64748B"},
        )
        apply_plotly_theme(fig_sig, height=max(230, 38 * len(sig_df) + 70), title="Gewichtung pro Signal")
        fig_sig.update_layout(
            xaxis_title="Punkte",
            yaxis_title="",
            yaxis={"categoryorder": "total ascending"},
            showlegend=has_multiple_types,
            legend={
                "orientation": "h",
                "yanchor": "bottom",
                "y": 1.02,
                "xanchor": "right",
                "x": 1.0,
                "title_text": "",
            },
        )
        st.plotly_chart(fig_sig, width="stretch", config=PLOTLY_CONFIG)

        st.dataframe(
            sig_df[["Signal", "weight", "Typ", "reason"]].rename(
                columns={"weight": "Gewicht", "reason": "Begründung"}
            ),
            width="stretch",
            hide_index=True,
        )
    else:
        st.success("Keine verdächtigen Bot-Signale für diesen Account ausgelöst.")

    with st.expander("Roh-Indikatoren & Profil-Metadaten (JSON)"):
        for reason in reasons:
            st.markdown(f"- {reason}")
        st.json({"indicators": ind, "profile_metadata": sanitize_profile_metadata(profile_meta)})


def _render_24h_activity_panel(
    account_posts: Sequence[Mapping[str, Any]],
    nlp_summary: Mapping[str, Any],
) -> None:
    """Render the 24h UTC posting bar chart, burst badge, and NLP summary expander."""
    render_section_header(
        "24h-Aktivitätsprofil (UTC)",
        subtitle="Zeitliche Verteilung aller erfassten Beiträge (00–23 Uhr UTC).",
        badge=f"{len(account_posts)} Posts",
    )
    hour_counts = Counter(
        dt.hour for p in account_posts if (dt := parse_iso_datetime(p.get("published_at"))) is not None
    )
    total_timed = sum(hour_counts.values())
    if total_timed >= 2:
        peak_hour, peak_cnt = hour_counts.most_common(1)[0]
        peak_pct = peak_cnt / total_timed * 100.0
        if peak_pct > 70.0:
            render_html(
                f'<div class="bd-burst-badge">⚡ Burst: {peak_pct:.0f} % Aktivität in 1 Stunde ({peak_hour:02d}:00 UTC)</div>'
            )

    all_hours = [f"{h:02d}" for h in range(24)]
    hours_df = pd.DataFrame(
        {
            "Stunde": all_hours,
            "Posts": [hour_counts.get(h, 0) for h in range(24)],
        }
    )
    fig_24h = px.bar(hours_df, x="Stunde", y="Posts", color_discrete_sequence=[PALETTE["cyan"]])
    apply_plotly_theme(fig_24h, height=295, title="Posting-Uhrzeiten (00–23 UTC)")
    fig_24h.update_layout(
        xaxis={
            "type": "category",
            "categoryorder": "array",
            "categoryarray": all_hours,
            "dtick": 2,
            "title": "Stunde (UTC)",
        },
        yaxis={"title": "Posts", "dtick": 1 if max(hours_df["Posts"].max(), 1) <= 10 else None},
    )
    st.plotly_chart(fig_24h, width="stretch", config=PLOTLY_CONFIG)

    if nlp_summary:
        with st.expander("NLP-Zusammenfassung", expanded=True):
            st.json(nlp_summary)


def _render_account_posts_table(
    account_posts: Sequence[Mapping[str, Any]],
    context_labels: Mapping[str, str],
) -> None:
    """Render the full table of posts and comments belonging to the inspected account."""
    privacy = is_privacy_mode()
    render_section_header(
        "Zugehörige Posts & Kommentare",
        subtitle=(
            "Statistische Aktivitäts- und Signal-Metriken (Originaltexte im öffentlichen Modus ausgeblendet)."
            if privacy
            else "Alle erfassten Beiträge dieses Accounts inkl. Cluster- und Signal-Metriken."
        ),
        badge=f"{len(account_posts)} Einträge",
    )
    if not account_posts:
        st.info("Keine Posts für diesen Account vorhanden.")
        return

    post_rows = []
    for post in account_posts:
        nlp_m = post.get("nlp_metrics") or {}
        beh_m = post.get("behavior_metrics") or {}
        ctx = str(post.get("target_context") or "")
        row: dict[str, Any] = {
            "Veröffentlicht": format_dt_short(post.get("published_at"), empty="-"),
            "Quelle": context_labels.get(ctx, extract_context_label(post)),
            "Antwort": bool(post.get("is_reply", False)),
            "Text": redact_post_text(
                post.get("text"),
                privacy_mode=privacy,
                text_len=post.get("_text_len"),
            ),
            "cluster_id": post.get("cluster_id") or "-",
            "hashtag_similarity": nlp_m.get("target_hashtag_similarity"),
            "hashtag_heterogeneity": nlp_m.get("hashtag_heterogeneity"),
            "Sync-Burst": bool(beh_m.get("in_sync_burst", False)),
            "Likes": int(post.get("like_count") or 0),
        }
        if not privacy:
            row["Link"] = extract_post_url(post) or ""
        post_rows.append(row)
    st.dataframe(
        pd.DataFrame(post_rows),
        width="stretch",
        hide_index=True,
        column_config=(
            None
            if privacy
            else {"Link": st.column_config.LinkColumn("Quelle", display_text="Öffnen ↗")}
        ),
    )


def render_account_dossier(
    acc: Mapping[str, Any],
    account_posts: Sequence[Mapping[str, Any]],
    context_labels: Mapping[str, str],
    account_labels: Mapping[str, Mapping[str, Any]] | None = None,
) -> None:
    """Render the Explainable AI Account Dossier (used inline in Master-Detail view)."""
    aid = str(acc["account_id"])
    ind = acc.get("indicators") or {}
    signals = ind.get("signals") or []
    reasons = ind.get("reasons") or []
    nlp_summary = ind.get("nlp_summary") or {}
    beh_summary = ind.get("behavior_summary") or {}
    ml_meta = ind.get("ml_calibrator") or {}
    profile_meta = acc.get("profile_metadata") or {}
    score = float(acc.get("bot_score") or 0.0)
    plat = str(acc.get("platform") or "")
    handle_str = str(acc.get("handle") or aid)

    labels_map = account_labels or {}
    current_label_row = labels_map.get(aid)
    current_label = str(current_label_row.get("label") or "").lower() if current_label_row else ""
    total_bot_labels = sum(1 for v in labels_map.values() if str(v.get("label") or "").lower() == "bot")
    total_human_labels = sum(1 for v in labels_map.values() if str(v.get("label") or "").lower() == "human")

    _render_dossier_header(
        acc,
        aid=aid,
        plat=plat,
        handle_str=handle_str,
        score=score,
        profile_meta=profile_meta,
        current_label=current_label,
    )
    _render_dossier_kpis(acc, plat=plat, score=score, ind=ind, profile_meta=profile_meta)
    _render_telemetry_strip(ml_meta, beh_summary, total_bot_labels, total_human_labels)
    _render_analyst_feedback_bar(
        aid=aid,
        plat=plat,
        current_label=current_label,
        current_label_row=current_label_row,
        total_bot_labels=total_bot_labels,
        total_human_labels=total_human_labels,
    )

    col_xai, col_24h = st.columns([3, 2])
    with col_xai:
        _render_xai_panel(ind, signals, reasons, profile_meta)
    with col_24h:
        _render_24h_activity_panel(account_posts, nlp_summary)

    _render_account_posts_table(account_posts, context_labels)
