"""Workspace 3: Investigation — Master-Detail Account Dossier and Suspicious Posts Feed."""

from __future__ import annotations

import html
import math
from typing import Any
from urllib.parse import quote

import pandas as pd
import streamlit as st

from ui.access import format_public_handle, is_privacy_mode
from ui.cache import (
    get_accounts_df_cached,
    get_export_csv_cached,
    get_export_json_cached,
    get_suspicious_posts_df_cached,
)
from ui.dashboard_data import (
    INVESTIGATION_MODE_ACCOUNTS,
    INVESTIGATION_MODE_POSTS,
    sort_accounts_dataframe,
)
from ui.dossier import render_account_dossier
from ui.sidebar import DashboardData, FilterState, ScopedData
from ui.theme import render_empty_state, render_evidence_card, render_header_bar, segmented_selector

_ACCOUNT_TABLE_COLS: list[str] = [
    "Handle",
    "Plattform",
    "Land",
    "Bot-Score",
    "Bot-Typ",
    "Verdächtige Posts",
    "Quellen / Ziele",
    "Alter (Tage)",
    "Top-3-Indikatoren",
]

_GROUP_COL_MAP: dict[str, str] = {
    "Bot-Typ": "Bot-Typ",
    "Quelle / Ziel": "Quellen / Ziele",
    "Land": "Land",
    "Plattform": "Plattform",
}

_EVIDENCE_CARD_LIMIT = 40
_TABLE_PAGE_SIZE = 200


def _paginate_dataframe(df: pd.DataFrame, *, key_prefix: str, item_label: str) -> pd.DataFrame:
    """Slice large DataFrames into 200-row pages so browser tables and dropdowns stay snappy."""
    total = len(df)
    if total <= _TABLE_PAGE_SIZE:
        return df

    total_pages = math.ceil(total / _TABLE_PAGE_SIZE)
    page_key = f"{key_prefix}_page"
    current_page = min(max(int(st.session_state.get(page_key, 1)), 1), total_pages)
    if st.session_state.get(page_key) != current_page:
        st.session_state[page_key] = current_page

    info_col, page_col = st.columns([4.2, 1.4])
    with page_col:
        page = int(
            st.number_input(
                f"Seite (1–{total_pages})",
                min_value=1,
                max_value=total_pages,
                step=1,
                key=page_key,
            )
        )
    start_idx = (page - 1) * _TABLE_PAGE_SIZE
    end_idx = min(start_idx + _TABLE_PAGE_SIZE, total)
    with info_col:
        st.caption(
            f"Zeige **{start_idx + 1}–{end_idx}** von **{total}** {item_label} "
            f"(Seite {page}/{total_pages} · begrenzt auf {_TABLE_PAGE_SIZE} Einträge pro Seite für hohe Performance)."
        )
    return df.iloc[start_idx:end_idx].reset_index(drop=True)


def _render_account_export_buttons(
    csv_col: Any,
    json_col: Any,
    view_df: pd.DataFrame,
    view_accounts: list[dict[str, Any]],
    export_key: tuple[Any, ...],
    timestamp_tag: str,
    privacy: bool,
) -> None:
    """Render CSV and JSON download buttons with cached payloads for the filtered accounts view."""
    privacy_help = "Rohdaten-Export im öffentlichen Datenschutz-Modus deaktiviert." if privacy else None
    with csv_col:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        csv_bytes = (
            b""
            if (privacy or view_df.empty)
            else get_export_csv_cached(("inv_acc_csv", *export_key), view_df)
        )
        st.download_button(
            label="CSV",
            data=csv_bytes,
            file_name=f"botdetec_accounts_{timestamp_tag}.csv",
            mime="text/csv",
            width="stretch",
            disabled=privacy or view_df.empty,
            help=privacy_help,
        )
    with json_col:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        json_bytes = (
            b""
            if (privacy or not view_accounts)
            else get_export_json_cached(("inv_acc_json", *export_key), view_accounts)
        )
        st.download_button(
            label="JSON",
            data=json_bytes,
            file_name=f"botdetec_accounts_{timestamp_tag}.json",
            mime="application/json",
            width="stretch",
            disabled=privacy or not view_accounts,
            help=privacy_help,
        )


def _render_accounts_table_or_groups(view_df: pd.DataFrame, acc_group: str) -> None:
    """Render either the flat selectable accounts table or grouped expanders."""
    col_cfg = {
        "Bot-Score": st.column_config.ProgressColumn(
            "Bot-Score", min_value=0, max_value=100, format="%.1f"
        ),
        "Alter (Tage)": st.column_config.NumberColumn(format="%.1f"),
    }
    if acc_group == "Keine":
        st.caption(
            "Tipp: Klicke links auf eine Zeile, um direkt darunter das vollständige Explainable-AI-Dossier zu laden."
        )
        event = st.dataframe(
            view_df[_ACCOUNT_TABLE_COLS],
            width="stretch",
            hide_index=True,
            column_config=col_cfg,
            on_select="rerun",
            selection_mode="single-row",
            key="inv_accounts_table",
        )
        selected_rows = event.selection.rows if event and hasattr(event, "selection") else []
        if selected_rows:
            clicked_aid = str(view_df.iloc[selected_rows[0]]["account_id"])
            if clicked_aid != st.session_state.get("_inv_last_table_aid"):
                st.session_state["_inv_last_table_aid"] = clicked_aid
                st.session_state["dossier_account_id"] = clicked_aid
                st.session_state["_dossier_sync_pending"] = True
        else:
            st.session_state["_inv_last_table_aid"] = None
        return

    group_col_name = _GROUP_COL_MAP[acc_group]
    for group_val, group_df in view_df.groupby(group_col_name, sort=False):
        with st.expander(
            f"{group_val} — {len(group_df)} Accounts · Ø Score {group_df['Bot-Score'].mean():.1f}",
            expanded=True,
        ):
            st.dataframe(
                group_df[_ACCOUNT_TABLE_COLS],
                width="stretch",
                hide_index=True,
                column_config=col_cfg,
            )


def _render_inline_dossier_selector(
    data: DashboardData,
    page_df: pd.DataFrame,
    privacy: bool,
) -> str:
    """Render the inline Dossier dropdown bar for the active page and return the selected account_id."""
    selectable_aids = page_df["account_id"].tolist()
    preselected = st.session_state.get("dossier_account_id")
    if preselected and preselected in data.accounts_by_id and preselected not in selectable_aids:
        selectable_aids = [preselected, *selectable_aids]
    default_idx = selectable_aids.index(preselected) if preselected in selectable_aids else 0

    if st.session_state.pop("_dossier_sync_pending", False) and preselected in selectable_aids:
        st.session_state["inv_dossier_select"] = preselected
    elif (
        "inv_dossier_select" in st.session_state
        and st.session_state["inv_dossier_select"] not in selectable_aids
    ):
        st.session_state["inv_dossier_select"] = selectable_aids[default_idx]
    resolved_idx = (
        selectable_aids.index(st.session_state["inv_dossier_select"])
        if st.session_state.get("inv_dossier_select") in selectable_aids
        else default_idx
    )

    def _format_option(aid: str) -> str:
        acc = data.accounts_by_id[aid]
        plat = str(acc.get("platform") or "")
        handle = format_public_handle(aid, acc.get("handle"), plat, privacy_mode=privacy)
        return f"[{plat.upper()}] {handle} — Score {float(acc.get('bot_score') or 0):.1f} ({acc.get('bot_type')})"

    st.markdown("<div style='height: 6px;'></div>", unsafe_allow_html=True)
    label_col, select_col, link_col = st.columns([1.6, 3.2, 1.5])
    with label_col:
        st.markdown(
            "<div style='padding-top: 0.42rem; font-weight: 600; color: #F8FAFC; font-size: 0.96rem;'>"
            "Aktives Account-Dossier</div>",
            unsafe_allow_html=True,
        )
    with select_col:
        chosen_dossier_aid = st.selectbox(
            "Aktives Account-Dossier",
            options=selectable_aids,
            index=resolved_idx,
            format_func=_format_option,
            label_visibility="collapsed",
            key="inv_dossier_select",
        )
        st.session_state["dossier_account_id"] = chosen_dossier_aid
    with link_col:
        if not privacy:
            st.markdown(
                f"<div style='padding-top: 0.48rem; text-align: right; font-size: 0.76rem; color: #94A3B8;' class='mono'>"
                f"Link: <code>?dossier={html.escape(quote(chosen_dossier_aid, safe=''))}</code></div>",
                unsafe_allow_html=True,
            )
    return str(chosen_dossier_aid)


def _render_accounts_master_detail(
    data: DashboardData,
    filters: FilterState,
    scoped: ScopedData,
) -> None:
    """Render Mode A: filterable suspicious accounts table linked to inline XAI Dossier."""
    thresh_col, sort_col, group_col, csv_col, json_col = st.columns([2.0, 2.0, 1.8, 1.1, 1.1])
    with thresh_col:
        acc_threshold = st.slider(
            "Schwellenwert (Bot-Score)",
            min_value=0,
            max_value=100,
            value=0 if filters.min_score > 0 else 50,
            step=5,
            key="inv_acc_threshold",
            help="Setze auf 0, um auch unauffällige Accounts im Dossier zu prüfen.",
        )
    with sort_col:
        acc_sort = str(
            st.selectbox(
                "Sortierung",
                options=[
                    "Bot-Score (absteigend)",
                    "Anzahl verdächtiger Kommentare",
                    "Quelle / Ziel",
                    "Neueste Aktivität",
                ],
                key="inv_acc_sort",
            )
            or "Bot-Score (absteigend)"
        )
    with group_col:
        acc_group = str(
            st.selectbox(
                "Gruppierung",
                options=["Keine", "Bot-Typ", "Quelle / Ziel", "Land", "Plattform"],
                key="inv_acc_group",
            )
            or "Keine"
        )

    privacy = is_privacy_mode()
    posts_by_acc = scoped.posts_by_account or data.posts_by_account_all
    base_df = get_accounts_df_cached(
        data.snapshot_version,
        scoped.scope_key,
        float(acc_threshold),
        privacy,
        scoped.accounts,
        posts_by_acc,
        data.context_labels,
    )
    view_df = sort_accounts_dataframe(base_df, sort_mode=acc_sort).reset_index(drop=True)
    view_accounts = (
        []
        if privacy
        else [
            data.accounts_by_id[aid]
            for aid in view_df["account_id"].tolist()
            if aid in data.accounts_by_id
        ]
    )

    export_key = (data.snapshot_version, scoped.scope_key, acc_threshold, acc_sort, privacy)
    _render_account_export_buttons(
        csv_col,
        json_col,
        view_df,
        view_accounts,
        export_key,
        scoped.timestamp_tag,
        privacy,
    )

    if view_df.empty:
        st.info(
            f"Keine Accounts mit Bot-Score >= {acc_threshold} in der aktuellen Auswahl. "
            "Regle den Schwellenwert links herunter, um alle Accounts anzuzeigen."
        )
        return

    page_df = _paginate_dataframe(view_df, key_prefix="inv_acc", item_label="Accounts")
    _render_accounts_table_or_groups(page_df, acc_group)
    chosen_dossier_aid = _render_inline_dossier_selector(data, page_df, privacy)
    render_account_dossier(
        acc=data.accounts_by_id[chosen_dossier_aid],
        account_posts=data.posts_by_account_all.get(chosen_dossier_aid, []),
        context_labels=data.context_labels,
        account_labels=data.account_labels,
    )


def _render_suspicious_posts_feed(data: DashboardData, scoped: ScopedData) -> None:
    """Render Mode B: searchable Evidence Cards or compact table of suspicious posts."""
    privacy = is_privacy_mode()
    thresh_col, search_col, sort_col, layout_col, export_col = st.columns([1.8, 2.8, 1.8, 1.4, 1.2])
    with thresh_col:
        post_thresh = st.slider(
            "Min. Account-Score",
            min_value=0,
            max_value=100,
            value=50,
            step=5,
            key="ev_post_thresh",
        )
    with search_col:
        search_q = st.text_input(
            "Suche" if privacy else "Volltextsuche",
            placeholder="Pseudonym, Land, Quelle, Signal..." if privacy else "Text, Handle, Land, Quelle, Signal...",
            key="ev_post_search",
        ).strip()
    with sort_col:
        post_sort = st.selectbox(
            "Sortierung",
            options=[
                "Bot-Score (absteigend)",
                "Neueste zuerst",
                "Likes (absteigend)",
                "Quelle",
            ],
            key="ev_post_sort",
        )
    with layout_col:
        post_layout = st.selectbox(
            "Darstellung",
            options=["Evidence Cards", "Kompakte Tabelle"],
            key="ev_post_layout",
        )

    susp_posts_df = get_suspicious_posts_df_cached(
        data.snapshot_version,
        scoped.scope_key,
        float(post_thresh),
        privacy,
        scoped.posts_by_selected_accounts,
        data.accounts_by_id,
        data.context_labels,
    )

    if search_q and not susp_posts_df.empty:
        ql = search_q.lower()
        mask = (
            susp_posts_df["Text"].str.lower().str.contains(ql, regex=False)
            | susp_posts_df["Autor"].str.lower().str.contains(ql, regex=False)
            | susp_posts_df["Land"].str.lower().str.contains(ql, regex=False)
            | susp_posts_df["Quelle"].str.lower().str.contains(ql, regex=False)
            | susp_posts_df["Verdachtsgrund"].str.lower().str.contains(ql, regex=False)
        )
        susp_posts_df = susp_posts_df[mask]

    if not susp_posts_df.empty:
        if post_sort == "Neueste zuerst":
            susp_posts_df = susp_posts_df.sort_values(by=["_published_ts", "Bot-Score"], ascending=[False, False])
        elif post_sort == "Likes (absteigend)":
            susp_posts_df = susp_posts_df.sort_values(by=["Likes", "Bot-Score"], ascending=[False, False])
        elif post_sort == "Quelle":
            susp_posts_df = susp_posts_df.sort_values(by=["Quelle", "Bot-Score"], ascending=[True, False])
        else:
            susp_posts_df = susp_posts_df.sort_values(by=["Bot-Score", "_published_ts"], ascending=[False, False])

    with export_col:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        posts_csv = (
            b""
            if (privacy or susp_posts_df.empty)
            else get_export_csv_cached(
                ("inv_posts", data.snapshot_version, scoped.scope_key, post_thresh, search_q, post_sort),
                susp_posts_df,
            )
        )
        st.download_button(
            label=f"CSV ({len(susp_posts_df)})",
            data=posts_csv,
            file_name=f"botdetec_suspicious_posts_{scoped.timestamp_tag}.csv",
            mime="text/csv",
            width="stretch",
            disabled=privacy or susp_posts_df.empty,
            help="Rohdaten-Export im öffentlichen Datenschutz-Modus deaktiviert." if privacy else None,
        )

    if susp_posts_df.empty:
        st.info("Keine verdächtigen Kommentare oder Posts für die aktuellen Filter gefunden.")
    elif post_layout == "Kompakte Tabelle":
        page_posts_df = _paginate_dataframe(susp_posts_df, key_prefix="inv_posts", item_label="Posts")
        table_cols = [
            "Plattform",
            "Autor",
            "Land",
            "Bot-Score",
            "Quelle",
            "Verdachtsgrund",
            "Text",
            "Veröffentlicht",
            "Likes",
        ]
        table_cfg: dict[str, Any] = {
            "Bot-Score": st.column_config.ProgressColumn(
                "Bot-Score", min_value=0, max_value=100, format="%.1f"
            ),
        }
        if not privacy:
            table_cols.append("Link")
            table_cfg["Link"] = st.column_config.LinkColumn("Quelle", display_text="Öffnen ↗")
        st.dataframe(
            page_posts_df[table_cols],
            width="stretch",
            hide_index=True,
            column_config=table_cfg,
        )
    else:
        st.caption(f"Zeige {min(len(susp_posts_df), _EVIDENCE_CARD_LIMIT)} von {len(susp_posts_df)} auffälligen Posts")
        for _, row in susp_posts_df.head(_EVIDENCE_CARD_LIMIT).iterrows():
            render_evidence_card(
                author=str(row["Autor"]),
                platform=str(row["Plattform"]),
                score=float(row["Bot-Score"]),
                bot_type=str(row["Bot-Typ"]),
                source=str(row["Quelle"]),
                published_at=str(row["Veröffentlicht"]),
                likes=int(row["Likes"]),
                text=str(row["Text"]),
                reasons_chips=(
                    list(row["_chips"])
                    if isinstance(row["_chips"], list)
                    else [str(row["Verdachtsgrund"])]
                ),
                url=None if privacy else (str(row["Link"]) or None),
                country_label=str(row.get("Land") or ""),
            )


def render_investigation_workspace(
    data: DashboardData,
    filters: FilterState,
    scoped: ScopedData,
) -> None:
    """Render Workspace 3: Investigation (Accounts/Dossier + Suspicious Posts)."""
    render_header_bar(
        title="Ermittlung",
        subtitle="Accounts nach Risiko filtern, per Zeilenklick im Explainable-AI-Dossier prüfen oder verdächtige Kommentare durchsuchen.",
        context_pills=scoped.active_pills,
        show_logo=False,
    )

    if not data.accounts:
        render_empty_state(
            title="Keine Daten für die Ermittlung vorhanden",
            subtitle="Wechsle zu «System & Methodik → Scans & Watchlist», um YouTube-Kanäle, X-Hashtags oder Reddit-Subreddits zu analysieren.",
        )
        return

    default_mode = st.session_state.get("investigation_mode", INVESTIGATION_MODE_ACCOUNTS)
    mode_options = [INVESTIGATION_MODE_ACCOUNTS, INVESTIGATION_MODE_POSTS]
    if st.session_state.pop("_inv_mode_sync_pending", False) and default_mode in mode_options:
        st.session_state["inv_mode_selector"] = default_mode
    inv_mode = segmented_selector(
        "Ansicht",
        options=mode_options,
        default=default_mode if default_mode in mode_options else INVESTIGATION_MODE_ACCOUNTS,
        key="inv_mode_selector",
    )
    st.session_state["investigation_mode"] = inv_mode

    if inv_mode == INVESTIGATION_MODE_ACCOUNTS:
        _render_accounts_master_detail(data, filters, scoped)
    else:
        _render_suspicious_posts_feed(data, scoped)
