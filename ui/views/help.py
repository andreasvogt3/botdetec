"""Help & Methodology workspace and first-visit welcome popup dialog for botdetec."""

from __future__ import annotations

import html
from typing import TYPE_CHECKING, TypedDict

import streamlit as st

from core.constants import (
    BOT_TYPE_BENIGN,
    BOT_TYPE_CAMPAIGN,
    BOT_TYPE_CLICKBAIT,
    BOT_TYPE_CRYPTO_SPAM,
    BOT_TYPE_ENGAGEMENT,
    RISK_CAMPAIGN_THRESHOLD,
    RISK_CRITICAL_THRESHOLD,
    RISK_WARNING_THRESHOLD,
)
from ui.dashboard_data import (
    ACTIVE_LEARNING_MIN_PER_CLASS,
    VIEW_CAMPAIGNS,
    VIEW_COMPARE,
    VIEW_HELP,
    VIEW_INVESTIGATION,
    VIEW_OVERVIEW,
    VIEW_SOURCES,
)
from ui.theme import (
    BOT_TYPE_COLORS,
    PALETTE,
    get_logo_data_uri,
    render_header_bar,
    render_html,
    render_platform_tag,
    render_section_header,
    render_severity_pill,
)

if TYPE_CHECKING:
    from ui.sidebar import DashboardData

WELCOME_POPUP_SHOWN_KEY = "_welcome_popup_shown"


class _WorkspaceDoc(TypedDict):
    num: str
    view: str
    title: str
    accent: str
    summary: str
    bullets: tuple[str, ...]


_WORKSPACES: tuple[_WorkspaceDoc, ...] = (
    {
        "num": "01",
        "view": VIEW_OVERVIEW,
        "title": "Lagebild & Weltkarte",
        "accent": PALETTE["cyan"],
        "summary": "Zentraler Überblick über die aktuelle Gefährdungslage im gewählten Filter-Scope.",
        "bullets": (
            "Executive KPIs: Analysierte Accounts, Hochverdächtige (>= 70), Kampagnen & Ø Bot-Score",
            "Interaktive Weltkarte der Herkunftsländer (YouTube-Kanal-Länder & X-Standorte) inkl. CSV-Export",
            "Risiko- & Bot-Typ-Verteilung sowie Top-5-Handlungsbedarf mit 1-Klick-Sprung ins Dossier",
        ),
    },
    {
        "num": "02",
        "view": VIEW_COMPARE,
        "title": "Vergleich (Benchmark)",
        "accent": PALETTE["violet"],
        "summary": "Direkter Benchmark über Kanäle, Subreddits, Hashtags, einzelne Posts oder ganze Plattformen.",
        "bullets": (
            "Drei Vergleichsebenen: Kanäle/Subreddits/Hashtags, Videos/Reddit-Posts und Plattformen",
            "Vergleichsmatrix inkl. CSV-Export, Ø Bot-Score, Bot-Rate (%) & 100%-Typ-Verteilung",
            "Bot-Score-Boxplots sowie Top-Herkunftsländer (Heatmap) oder 24h-Aktivitätsprofil (UTC)",
        ),
    },
    {
        "num": "03",
        "view": VIEW_INVESTIGATION,
        "title": "Ermittlung (Accounts, Dossier & Kommentare)",
        "accent": PALETTE["critical"],
        "summary": "Tiefenanalyse einzelner Accounts mit vollständig erklärbarem AI-Dossier und Evidence Cards.",
        "bullets": (
            "Kompakt-Tabelle aller verdächtigen Accounts inkl. Gruppierung, Sortierung & CSV-/JSON-Export",
            "Explainable-AI-Dossier: jedes ausgelöste Signal mit Punktwert, ML-/Entropie-Telemetrie & 24h-Profil",
            "Human-in-the-Loop-Feedback (Bot / Mensch) für Active Learning sowie Evidence Cards verdächtiger Posts",
        ),
    },
    {
        "num": "04",
        "view": VIEW_CAMPAIGNS,
        "title": "Kampagnen & Netzwerk",
        "accent": PALETTE["warning"],
        "summary": "Visualisiert koordinierte Bot-Cluster und Akteursnetzwerke als interaktiven Graphen.",
        "bullets": (
            "Erkennt zielbezogene und zielübergreifende Kampagnen (cross_target) über mehrere Scans hinweg",
            "Kanten-Filter für Text-Cluster, Narrativ-Cluster (LLM), Ko-Aktivität, Sync-Bursts & Antwortketten",
            "Hebt den frühesten Account im Netzwerk automatisch als ★ Patient Zero hervor",
        ),
    },
    {
        "num": "05",
        "view": VIEW_SOURCES,
        "title": "Scans & Watchlist",
        "accent": PALETTE["safe"],
        "summary": "Steuerzentrale für Live-Scans, die automatische Watchlist und ML-Rekalibrierung.",
        "bullets": (
            "Live-Scans für YouTube-Kanäle/-Videos, Reddit-Subreddits/-Threads und X-Hashtags",
            "Persistente Watchlist (aktiv/pausiert, Einzel-Scan, Komplett-Scan) & 1-Klick-ML-Rekalibrierung",
            "In öffentlichen Read-Only-Instanzen schreibgeschützt (optional per Admin-Passwort entsperrbar)",
        ),
    },
)

_SCORING_STEPS: tuple[tuple[str, str], ...] = (
    (
        "Indikator-Prüfung & Roh-Score",
        "Alle ausgelösten Profil-, Inhalts-, NLP-, Entropie-, Ko-Aktivitäts- und ML-Signale werden "
        "aufaddiert. Jedes Signal ist eindeutig als Stark oder Schwach klassifiziert.",
    ),
    (
        "Organische Dämpfung (× 0,35)",
        "Etablierte, unauffällige Accounts (>= 365 Tage ohne Standard-Avatar oder etablierte Reddit-Nutzer "
        "bzw. Moderatoren) mit höchstens 1 starkem Signal und ohne Hochrisiko-Flag werden mit 0,35 gedämpft.",
    ),
    (
        "Multi-Signal-False-Positive-Deckel",
        "Kein einzelnes Merkmal (z. B. ein neuer Account, Ironie oder ein YouTube-Zuschauer ohne Uploads) "
        "kann allein einen hohen Bot-Score auslösen. Erst ab >= 3 starken Signalen ist der Bereich >= 70 erreichbar.",
    ),
    (
        "Optionales Active Learning (Human-in-the-Loop)",
        f"Ab mindestens {ACTIVE_LEARNING_MIN_PER_CLASS} bestätigten Bot- und {ACTIVE_LEARNING_MIN_PER_CLASS} "
        "Mensch-Labels kalibriert eine erklärbare L2-LogisticRegression den Regel-Score (25–40 % Gewicht). "
        "Accounts mit 0 starken Signalen bleiben dennoch auf maximal 35 gedeckelt.",
    ),
    (
        "Klassifikation in 5 Bot-Typen",
        f"Erst ab Bot-Score >= {RISK_CAMPAIGN_THRESHOLD:.0f} und mindestens 2 starken Signalen wird ein "
        "Bot-Typ vergeben (sonst immer Unauffällig).",
    ),
)

_BOT_TYPE_DESCRIPTIONS: tuple[tuple[str, str], ...] = (
    (
        BOT_TYPE_CRYPTO_SPAM,
        "Scam-Call-to-Action erkannt oder verdächtige URL kombiniert mit Hashtag-Hijacking bzw. Scam-Antwortkette.",
    ),
    (
        BOT_TYPE_CLICKBAIT,
        "Verdächtige URL / Shortener, Unicode-/Homoglyphen-Obfuskation oder Teilnahme an einer Scam-Antwortkette.",
    ),
    (
        BOT_TYPE_CAMPAIGN,
        "Koordiniertes Text-/Spintax-Cluster, semantisches Narrativ-Cluster (LLM-Paraphrasen) oder zielübergreifende Ko-Aktivität.",
    ),
    (
        BOT_TYPE_ENGAGEMENT,
        "Auffälliges Follower/Following-Verhältnis, zeitlicher Sync-Burst, maschinelle Taktung oder 24/7-Aktivität ohne Schlafpause.",
    ),
    (
        BOT_TYPE_BENIGN,
        f"Alle Accounts unterhalb von Score {RISK_CAMPAIGN_THRESHOLD:.0f} oder mit weniger als 2 starken Signalen.",
    ),
)

_CROSS_PLATFORM_SIGNALS: tuple[tuple[str, str, str, str], ...] = (
    ("Verdächtige URL / Scam-CTA", "+22", "Stark", "Phishing-/Krypto-TLDs, URL-Shortener, Wallet-/Airdrop-CTAs"),
    ("Sehr junger Account (< 14 T.)", "+18", "Stark", "Account-Alter unter 14 Tagen (alternativ zu < 30 Tagen)"),
    ("Text-Cluster / Spintax", "+18", "Stark", ">= 2 Accounts posten nahezu identische Texte im selben Ziel (DBSCAN)"),
    ("Scam-Antwortkette", "+16", "Stark", "Teilnahme an YouTube-/Reddit-Antwortkette mit Scam-URLs oder Obfuskation"),
    ("Zielübergreifende Ko-Aktivität", "+16", "Stark", "Gemeinsames Auftreten über mehrere Ziele/Kanäle (mit Einzelkanal-FP-Schutz)"),
    ("24/7-Aktivität ohne Schlafpause", "+16", "Stark", ">= 12 Posts, aktiv in >= 20/24 UTC-Stunden, längste Pause <= 2h"),
    ("Unicode-Obfuskation", "+15", "Stark", "Zero-Width-Zeichen, Fancy-Fonts oder gemischte Skripte (ohne Emoji-Fehlalarme)"),
    ("Numerisches Handle", "+14", "Stark", "Bot-Präfixe mit Ziffern oder auffällig lange Ziffernfolgen im Handle"),
    ("Zeitlicher Sync-Burst", "+14", "Stark", "Synchrones Posten innerhalb <= 60s mit >= 2 weiteren Accounts"),
    ("Semantisches Narrativ-Cluster (LLM)", "+14", "Stark", ">= 3 Accounts teilen umformulierte Kernbotschaft (MiniLM-Embeddings)"),
    ("Maschinelle Posting-Taktung", "+14", "Stark", "Cron-ähnlich regelmäßige Intervalle (Variationskoeffizient CV <= 0,18)"),
    ("Junger Account (< 30 T.)", "+10", "Stark", "Account-Alter zwischen 14 und 30 Tagen"),
    ("ML-Anomalie (IsolationForest)", "+10", "Schwach", "Statistischer Verhaltens-Ausreißer (>= 78/100); bewusst schwach gewichtet"),
)

_PLATFORM_SIGNALS: dict[str, tuple[tuple[str, str, str, str], ...]] = {
    "X (Twitter)": (
        ("Hashtag-Hijacking", "+18", "Stark", "Geringe Text-Ähnlichkeit zum Ziel-Hashtag + hohe Themen-Streuung"),
        ("Auffälliges Follower-Verhältnis", "+16", "Stark", "Following >= 200 und Follower/Following < 0,05"),
        ("Standard-Avatar", "+14", "Stark", "Unverändertes Standard-Profilbild auf X"),
        ("Erhöhte Hashtag-Streuung", "+10", "Stark", "Moderater Hijacking-Score bei >= 4 Hashtags"),
        ("Hashtag-Stuffing", "+10", "Stark", ">= 5 thematisch gestreute Hashtags in einem Post"),
    ),
    "YouTube": (
        ("Junger 0-Video-Kanal", "+12", "Schwach", "Kanal < 60 Tage alt, 0 Videos & versteckte/<= 5 Abos"),
        ("0 Videos & versteckte Abos", "+10", "Schwach", "0 eigene Videos und ausgeblendete Abonnentenzahl"),
        ("Keine eigenen Videos", "+4", "Schwach", "Reines Zuschauer-Profil ohne Uploads (allein unauffällig)"),
    ),
    "Reddit": (
        ("Junger Account mit Minimal-Karma", "+16", "Stark", "Account < 30 Tage alt mit <= 10 Gesamt-Karma"),
        ("Sleeper-Account", "+12", "Schwach", ">= 180 Tage alt, aber <= 25 Gesamt-Karma"),
        ("Auto-generiertes Reddit-Handle", "+10", "Schwach", "Standard-Muster Wort-Wort-Ziffern (entfällt für etablierte Nutzer)"),
        ("Standard-Avatar (Default-Snoo)", "+8", "Schwach", "Standard-Reddit-Avatar (entfällt für etablierte Nutzer)"),
    ),
}

_EXAMPLES: tuple[tuple[str, float, str, str], ...] = (
    (
        "Regulärer YouTube-Zuschauer",
        1.4,
        BOT_TYPE_BENIGN,
        "3 Jahre alter Account, eigenes Profilbild, 0 Uploads (+4, Schwach). 0 starke Signale → "
        "organische Dämpfung (4 × 0,35) = 1,4.",
    ),
    (
        "Neuer, harmloser Reddit-Nutzer",
        35.0,
        BOT_TYPE_BENIGN,
        "5 Tage alt (+18, Stark), Auto-Handle (+10, Schwach), Standard-Avatar (+8, Schwach) → "
        "Roh-Score 36, aber nur 1 starkes Signal → False-Positive-Deckel greift bei 35,0.",
    ),
    (
        "Koordinierter Spam-Bot",
        86.0,
        BOT_TYPE_CRYPTO_SPAM,
        "2 Tage alt (+18), numerisches Handle (+14), Scam-URL (+22), Text-Cluster (+18), "
        "Sync-Burst (+14) → 5 starke Signale, kein Deckel → 86,0.",
    ),
)


def _render_project_section(*, compact: bool = False) -> None:
    """Render the project introduction, platforms, and filter overview."""
    logo_uri = get_logo_data_uri()
    logo_html = (
        f'<img src="{logo_uri}" class="bd-help-hero-logo" alt="Bot Detector Logo" />'
        if logo_uri
        else ""
    )
    render_html(
        f"""
        <div class="bd-help-hero">
            {logo_html}
            <div>
                <div class="bd-help-hero-title">Bot Detector — DETECT • ANALYZE • OSINT</div>
                <p class="bd-help-hero-text">
                    Eine modulare Open-Source-Plattform zur transparenten Erkennung koordinierter Bots,
                    Spam-Netzwerke und Einflusskampagnen auf
                    {render_platform_tag("youtube")} <strong>YouTube</strong>,
                    {render_platform_tag("x")} <strong>X (Twitter)</strong> und
                    {render_platform_tag("reddit")} <strong>Reddit</strong>.
                </p>
            </div>
        </div>
        """
    )

    render_html(
        """
        <div class="bd-help-grid bd-help-grid-3">
            <div class="bd-help-card" style="--accent: #38BDF8;">
                <div class="bd-help-card-head">
                    <div class="bd-help-card-title">Automatisierte Datenerfassung</div>
                    <span class="bd-help-card-num">PIPELINE</span>
                </div>
                <p class="bd-help-card-body">
                    Eine gestaffelte Watchlist erfasst regelmäßig aktuelle YouTube-Videos,
                    Reddit-Threads und X-Hashtags inkrementell und duplikatfrei in Neon PostgreSQL.
                </p>
            </div>
            <div class="bd-help-card" style="--accent: #A78BFA;">
                <div class="bd-help-card-head">
                    <div class="bd-help-card-title">Lokale KI &amp; Explainable AI</div>
                    <span class="bd-help-card-num">NLP + ML</span>
                </div>
                <p class="bd-help-card-body">
                    Satz-Embeddings, Entropie-Checks, Ko-Aktivitäts-Graphen und IsolationForest
                    laufen lokal im RAM. Jeder Score ist im Account-Dossier punktgenau nachvollziehbar.
                </p>
            </div>
            <div class="bd-help-card" style="--accent: #14B8A6;">
                <div class="bd-help-card-head">
                    <div class="bd-help-card-title">Globale Sidebar-Filter</div>
                    <span class="bd-help-card-num">SCOPE</span>
                </div>
                <p class="bd-help-card-body">
                    Über die linke Sidebar lassen sich Plattform, YouTube-Kanal, einzelnes Ziel,
                    Mindest-Bot-Score und Bot-Typ filtern — alle Arbeitsbereiche passen sich live an.
                </p>
            </div>
        </div>
        """
    )

    if not compact:
        st.info(
            "Hinweis: In der öffentlichen Instanz sind alle Analysen, Weltkarten, Vergleiche, "
            "Dossiers, Graphen und Exporte frei zugänglich. Live-Scans und Watchlist-Änderungen "
            "sind im Read-Only-Modus geschützt und stehen beim Selbst-Hosten oder nach Admin-Unlock bereit."
        )


def _render_workspaces_section(*, show_jump_buttons: bool = False) -> None:
    """Render cards explaining all 5 operational workspaces."""
    cards_html: list[str] = []
    for ws in _WORKSPACES:
        bullets = "".join(f"<li>{html.escape(b)}</li>" for b in ws["bullets"])
        cards_html.append(
            f'<div class="bd-help-card" style="--accent: {ws["accent"]};">'
            f'<div class="bd-help-card-head">'
            f'<div class="bd-help-card-title">{html.escape(ws["title"])}</div>'
            f'<span class="bd-help-card-num">BEREICH {html.escape(ws["num"])}</span>'
            f"</div>"
            f'<p class="bd-help-card-body">{html.escape(ws["summary"])}</p>'
            f'<ul class="bd-help-card-list">{bullets}</ul>'
            f"</div>"
        )
    render_html(f'<div class="bd-help-grid">{"".join(cards_html)}</div>')

    if show_jump_buttons:
        st.caption("Direkt in einen Arbeitsbereich springen:")
        cols = st.columns(len(_WORKSPACES))
        for col, ws in zip(cols, _WORKSPACES, strict=True):
            view_id = ws["view"]
            short_title = ws["title"].split(" (")[0]
            with col:
                if st.button(short_title, key=f"help_jump_{ws['num']}", width="stretch"):
                    st.session_state["active_view"] = view_id
                    st.rerun()


def _render_scoring_section(*, compact: bool = False) -> None:
    """Render the Bot-Score scale, 5-step pipeline, FP caps, bot types, and signal weights."""
    render_html(
        f"""
        <div class="bd-score-band-grid">
            <div class="bd-score-band" style="--band-color: {PALETTE["safe"]};">
                {render_severity_pill(15.0, "UNAUFFÄLLIG")}
                <div class="bd-score-band-range">0 – {RISK_WARNING_THRESHOLD - 0.1:.0f}</div>
                <div class="bd-score-band-desc">
                    Keine oder nur schwache Einzelhinweise. Normales Nutzerverhalten.
                </div>
            </div>
            <div class="bd-score-band" style="--band-color: {PALETTE["warning"]};">
                {render_severity_pill(55.0, "AUFFÄLLIG")}
                <div class="bd-score-band-range">{RISK_WARNING_THRESHOLD:.0f} – {RISK_CRITICAL_THRESHOLD - 1:.0f}</div>
                <div class="bd-score-band-desc">
                    Mittleres Risiko: mindestens 2 starke Signale erkannt — nähere Prüfung sinnvoll.
                </div>
            </div>
            <div class="bd-score-band" style="--band-color: {PALETTE["critical"]};">
                {render_severity_pill(82.0, "KRITISCH / BOT")}
                <div class="bd-score-band-range">{RISK_CRITICAL_THRESHOLD:.0f} – 100</div>
                <div class="bd-score-band-desc">
                    Hohes Risiko: erst ab mindestens 3 starken Signalen erreichbar (strenger FP-Schutz).
                </div>
            </div>
        </div>
        """
    )

    steps_html = "".join(
        f'<div class="bd-step-item">'
        f'<div class="bd-step-badge">{idx}</div>'
        f"<div>"
        f'<div class="bd-step-title">{html.escape(title)}</div>'
        f'<div class="bd-step-desc">{html.escape(desc)}</div>'
        f"</div></div>"
        for idx, (title, desc) in enumerate(_SCORING_STEPS, start=1)
    )
    render_html(f'<div class="bd-step-list">{steps_html}</div>')

    with st.expander("Multi-Signal-False-Positive-Deckel (Warum Einzelsignale keinen Fehlalarm auslösen)", expanded=not compact):
        st.markdown(
            "| Anzahl **starker** Signale | Maximaler Regel-Score | Wirkung |\n"
            "| :---: | :---: | :--- |\n"
            "| **0** | **20** | Bleibt immer im unauffälligen Bereich (`< 40`) |\n"
            "| **1** | **35** | Bleibt immer unterhalb der Verdachtsschwelle (`< 40`) |\n"
            "| **2** | **64** | Maximal mittleres Risiko (`40–69`), niemals Hochrisiko (`>= 70`) |\n"
            "| **>= 3** | **100** | Voller Risiko-Bereich ab `70` freigeschaltet |"
        )

    with st.expander("Die 5 Bot-Typen im Überblick", expanded=not compact):
        type_cards = "".join(
            f'<div class="bd-type-card" style="--type-color: {BOT_TYPE_COLORS.get(name, PALETTE["primary"])};">'
            f'<div class="bd-type-name">{html.escape(name)}</div>'
            f'<div class="bd-type-desc">{html.escape(desc)}</div>'
            f"</div>"
            for name, desc in _BOT_TYPE_DESCRIPTIONS
        )
        render_html(type_cards)

    with st.expander("Alle Scoring-Indikatoren & Punktwerte (Plattformübergreifend & Plattformspezifisch)", expanded=False):
        st.markdown("**Plattformübergreifende Signale (YouTube, X & Reddit)**")
        rows = "\n".join(
            f"| {name} | **{pts}** | {strength} | {desc} |"
            for name, pts, strength, desc in _CROSS_PLATFORM_SIGNALS
        )
        st.markdown(
            "| Indikator | Punkte | Stärke | Auslöse-Bedingung |\n"
            "| :--- | :---: | :---: | :--- |\n"
            f"{rows}"
        )
        for plat_name, sigs in _PLATFORM_SIGNALS.items():
            st.markdown(f"**{plat_name}**")
            p_rows = "\n".join(
                f"| {name} | **{pts}** | {strength} | {desc} |"
                for name, pts, strength, desc in sigs
            )
            st.markdown(
                "| Indikator | Punkte | Stärke | Auslöse-Bedingung |\n"
                "| :--- | :---: | :---: | :--- |\n"
                f"{p_rows}"
            )

    with st.expander("Rechenbeispiele aus der Praxis", expanded=False):
        ex_html = "".join(
            f'<div class="bd-example-card">'
            f'<div class="bd-example-head">'
            f'<span class="bd-example-title">{html.escape(title)}</span>'
            f"<span>{render_severity_pill(score)} "
            f'<span class="bd-chip">{html.escape(bot_type)}</span></span>'
            f"</div>"
            f'<div class="bd-example-body">{html.escape(body)}</div>'
            f"</div>"
            for title, score, bot_type, body in _EXAMPLES
        )
        render_html(ex_html)


@st.dialog("Willkommen bei Bot Detector — Einführung & Methodik", width="large")
def render_welcome_dialog() -> None:
    """Render the interactive first-visit introduction & Bot-Score popup dialog."""
    tab_proj, tab_ws, tab_score = st.tabs(
        ["Projekt & Überblick", "Arbeitsbereiche", "Bot-Score & Methodik"]
    )
    with tab_proj:
        _render_project_section(compact=True)
    with tab_ws:
        _render_workspaces_section(show_jump_buttons=False)
    with tab_score:
        _render_scoring_section(compact=True)

    st.divider()
    col_full, col_close = st.columns([1.2, 1.0])
    with col_full:
        if st.button("Vollständige Hilfe-Seite öffnen", key="welcome_open_help", width="stretch"):
            st.session_state["active_view"] = VIEW_HELP
            st.rerun()
    with col_close:
        if st.button("Zum Dashboard →", type="primary", key="welcome_close_dialog", width="stretch"):
            st.rerun()


def maybe_open_welcome_dialog() -> None:
    """Open the welcome popup automatically once per session on initial page load."""
    if st.session_state.get(WELCOME_POPUP_SHOWN_KEY):
        return
    if st.query_params.get("dossier"):
        st.session_state[WELCOME_POPUP_SHOWN_KEY] = True
        return
    if st.session_state.get("active_view") == VIEW_HELP:
        st.session_state[WELCOME_POPUP_SHOWN_KEY] = True
        return
    st.session_state[WELCOME_POPUP_SHOWN_KEY] = True
    render_welcome_dialog()


def render_help_workspace(data: DashboardData) -> None:
    """Render the dedicated Help & Methodology workspace reachable via the sidebar."""
    render_header_bar(
        "Hilfe & Methodik",
        "Projektvorstellung, Erklärung aller 5 Arbeitsbereiche und transparente Aufschlüsselung des Bot-Scores.",
        context_pills=[
            f"{len(data.accounts)} Accounts in Neon",
            f"{len(data.posts)} Posts",
            f"{len(data.campaigns)} Kampagnen",
        ],
    )

    tab_proj, tab_ws, tab_score = st.tabs(
        ["Projekt & Überblick", "Die 5 Arbeitsbereiche", "Bot-Score & Methodik"]
    )

    with tab_proj:
        render_section_header(
            "Was ist Bot Detector?",
            subtitle="Architektur, Datenquellen und Funktionsweise der Plattform im Überblick.",
        )
        _render_project_section(compact=False)
        if st.button("Einführungs-Popup erneut anzeigen", key="help_reopen_welcome"):
            render_welcome_dialog()

    with tab_ws:
        render_section_header(
            "Die 5 Arbeitsbereiche im Dashboard",
            subtitle="Jeder Bereich reagiert dynamisch auf die globalen Filter in der linken Sidebar.",
        )
        _render_workspaces_section(show_jump_buttons=True)

    with tab_score:
        render_section_header(
            "Wie entsteht der Bot-Score (0–100)?",
            subtitle="Multi-Signal-Scoring mit False-Positive-Schutz, organischer Dämpfung und optionalem Active Learning.",
        )
        _render_scoring_section(compact=False)
