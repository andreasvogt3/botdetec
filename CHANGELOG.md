# Changelog

Alle nennenswerten Änderungen an **Bot Detector (`botdetec`)** werden in dieser Datei dokumentiert.

Das Format orientiert sich an [Keep a Changelog](https://keepachangelog.com/de/1.1.0/).

---

## [v0.0.7-alpha] – 2026-12-27

### Hinzugefügt
- **Hybride automatische Inhalts-, Framing- & Rhetorik-Auswertung (`core/intelligence/content.py`, `core/intelligence/llm_synthesizer.py`):**
  - **Ebene 1 (Immer aktiv, 0 € & Zero-Dependencies):** Deterministische Framing- & Tonalitäts-Analyse in 6 OSINT-Kategorien (*Eskalation & Bedrohung*, *Medien- & Institutionskritik*, *Empörung & Polarisierung*, *Finanz- & Krypto-Köder*, *Appell & Mobilisierung*, *Sachlich / Diskursiv*) inkl. **Direktvergleich Auffällig (`≥ 40`) vs. organische Baseline (`< 40`)** sowie 5 Rhetorik-Detektoren (*Copy-Paste-Talking-Points*, *ALL-CAPS-Eskalation*, *Whataboutism & Suggestivfragen*, *Link-/Kontakt-CTAs*, *Themen-Hijacking*).
  - **Ebene 2 (Optionaler Batch-KI-Redakteur via Gemini Flash):** Wenn `GEMINI_API_KEY` in `.env` bzw. als GitHub-Actions-Secret gesetzt ist, reichert der Batch-Job die Auswertungen über die Gemini-REST-API (Zero-SDK, strikt anonymisierte & PII-bereinigte Textproben, JSON-Schema-Validierung + automatischer Fallback auf Ebene 1) mit redaktionellen deutschen Überschriften, 2–3-Satz-Synthesen, Hauptthesen und Klartext-Titeln für Narrativ-Cluster an.
- **Persistente PII-freie Tabelle `content_insights`, CLI & CI (`database/schema.sql`, `database/db_client.py`, `pipeline/runner.py`, `main.py`, `.github/workflows/watchlist_scan.yml`):**
  - Neue Tabelle `content_insights` speichert ausschließlich abstrahierte, PII-freie Briefings (100 % kompatibel mit `PUBLIC_PRIVACY_MODE` / `omit_post_text=True` und 0 ms Latenz auf Streamlit Cloud).
  - Neuer CLI-Befehl `python3 main.py insights [--platform ...] [--no-llm]`, automatische Aktualisierung am Ende von `recalibrate` sowie in jedem 3h-Watchlist-CI-Lauf.
- **Nahtlose Dashboard- & Report-Integration (`ui/views/overview_intelligence.py`, `ui/views/overview.py`, `ui/views/campaigns.py`, `ui/visuals.py`, `core/intelligence/report.py`):**
  - **Konflikt-Dossier:** Neuer 2-spaltiger Block **„Inhaltliche Auswertung“** (Modus-Badge, Datenbasis, Synthese, Hauptthesen, Rhetorik-Chips + horizontaler **Framing-Vergleich Auffällig vs. Baseline**) sowie aufgewertete Klartext-Titel auf Narrativ-Karten.
  - **Kampagnen-Briefing:** Kompakter Callout **„Inhaltlicher Fokus“** direkt in der Kampagnen-Karte.
  - **Markdown-Export (`.md`):** Neuer Abschnitt `5. Inhaltliche Auswertung & Framing-Vergleich`.

### Qualitätssicherung
- Neue Test-Suite `tests/test_content_insights_v07.py`: Framing-Klassifikation, PII-Anonymisierung, Auffällig-vs.-Baseline-Lift, Gemini-Fallback & gemockte Hybrid-Anreicherung inkl. PII-Scrubber, HTML-Escaping, Markdown-Export und CLI-Parser.
- `ruff check` & `mypy`: 0 Fehler in allen 32 geprüften Dateien (McCabe `C901 <= 15`).
- `pytest`: **83/83 Tests bestanden** + visuelle Chromium-Verifikation des Konflikt-Dossiers (`0 JS-Fehler`).

---

## [v0.0.6-alpha] – 2026-12-26

### Geändert & Neu gestaltet
- **Fokussierte 4-Workspace-Architektur (`app.py`, `ui/dashboard_data.py`, `ui/views/networks.py`, `ui/views/system.py`):**
  - Konsolidierung von 6 auf 4 klare Arbeitsbereiche: **Lagebild**, **Netzwerke & Vergleich** (Kampagnen-Graph + Quellen-Benchmark per Segmented Control), **Ermittlung** (Accounts/Dossier + Verdächtige Posts) und **System & Methodik** (Scans & Watchlist + Hilfe & Methodik).
  - Entfernung des blockierenden Erstbesuchs-Welcome-Popups beim Laden des Dashboards (weiterhin optional im Bereich *System & Methodik → Hilfe & Methodik* aufrufbar).
  - Alle Legacy-View-Konstanten (`VIEW_CAMPAIGNS`, `VIEW_COMPARE`, `VIEW_SOURCES`, `VIEW_HELP`) bleiben als Aliase abwärtskompatibel erhalten.
- **Schlanke Sidebar & neuer Konfliktfeld-Filter (`ui/sidebar.py`, `ui/cache.py`):**
  - 16:9-Bot-Detector-Banner mit kompakter Bestandsanzeige (inkl. Base64-Data-URI-Fix), entfernte Sidebar-Watchlist-Liste, direkte Schnellfilter für Plattform (`Alle · YT · RD · X`) und **Themen-/Konfliktfeld** (*Ukraine / Russland*, *Nahost / Israel-Gaza*, *Iran*, *Taiwan / China* usw.) sowie eingeklappte `Erweiterte Filter`.
- **„3D-Globus-Kommandozentrale“ & Theater-Command-UI (`ui/globe_data.py`, `ui/globe_stage.py`, `ui/constellation_stage.py`, `ui/visuals.py`, `ui/styles.css`, `.streamlit/config.toml`, `ui/views/overview.py`, `ui/views/overview_intelligence.py`, `ui/geo.py`, `core/intelligence/trends.py`):**
  - **Interaktiver 60-fps-3D-Erdglobus (bidirektionale Streamlit-Komponente, Zero-CDN):** Echte sphärische NOAA-Dot-Matrix-Kontinente (`2.027` Land-/Küstenpunkte + 35 Nachtlicht-Hubs), frei drehbar per Drag-Inertia, automatischer Kameraflug auf Konfliktzonen, kollisionsfreie Europa-/Nahost-Labels, animierte **3D-Telemetrie-Arcs**, pulsierende Konflikt-Radar-Ringe sowie beruhigtes, entschlacktes HUD (kompaktes Lage-Badge + Themen-Pills oben, 1 schlankes Rechts-Panel *Konflikt-Brennpunkte*, ohne überladenes Links-HUD, Bottom-Dock oder UTC-Deko) über `st.components.v1.declare_component` (`ui/components/globe_command/index.html`) — alle Klicks navigieren nativ ohne Sandbox-Block.
  - **Integriertes Konflikt- & Themen-Dossier:** Bei Wahl eines Konfliktfelds öffnet sich ein eigenes Theater-Dossier mit **Radial-Bedrohungs-Gauge (0–100)**, leuchtendem **Narrativ- & Motiv-Fluss (`go.Sankey`)** (`Plattform → Fokus → Motiv`) und **24h-UTC Aktivitäts-Radar (`go.Scatterpolar`)** inkl. sauber platzierter Legende und markiertem Ruhefenster-Sektor.
  - **60-fps-Physik-Konstellation & Konflikt × Plattform Matrix (`ui/constellation_stage.py`, `ui/components/constellation/index.html`, `ui/network_graph.py`, `ui/views/campaigns.py`):** Bidirektionaler HTML5-Canvas-Physikgraph (ziehbare Bot-Knoten, Neon-Kantenpulse, Patient-Zero-Doppelsonar, nativer 1-Klick-Sprung ins Account-Dossier, Umschalter auf Plotly-Graph), **Konflikt × Plattform Heatmap-Matrix**, Risk-Gauge-Briefing-Karte sowie sichtbare `v0.0.5`-Signale (`topic_keywords`, `conflict_topic`, `cross_target_duplicate`).
  - **Ruhige Einstiegs-Architektur & Metrik-Transparenz (`app.py`, `ui/visuals.py`, `ui/theme.py`, `ui/globe_stage.py`, `ui/views/overview.py`, `core/intelligence/trends.py`):** Standardmäßig eingeklappte Sidebar (`initial_sidebar_state="collapsed"`) für maximale Bühnenbreite, schmaler 1-Zeilen-Einstiegsstreifen, entfernte doppelte Themen-Leiste, schlanke 3-Zeilen-KPI-Karten mit `ⓘ`-Erklär-Tooltips, standardmäßig eingeklappte *Detail-Analyse & Export*-Sektion (5 Tabs), ehrliche **Ø Bot-Scores (0–100)** bei *Aktiven Narrativen* sowie PII-freie deutsche 1-Satz-Erklärungen für jedes Narrativ-Cluster.

### Qualitätssicherung
- `tests/test_theater_ui_v06.py`: Unit-Test-Suite für angereicherte Konflikt-Telemetrie (Threat-Score, Sparklines, Konflikt × Plattform Matrix, Multi-Plattform-Sankey, echte Cluster-Ø-Scores & PII-freie deutsche Narrativ-Zusammenfassungen), Orientierungs-Strip, Inline-SVG-/Glass-Karten, NOAA-Erd-Dot-Matrix, 3D-Globus-Stage (inkl. XSS-Escaping) und Physik-Konstellation.
- `tests/test_dashboard_performance.py`: Streamlit-`AppTest`-Smoke-Tests für alle 4 Workspaces sowie End-to-End-Roundtrip (*Konflikt-Brennpunkt `Fokus →` → Konflikt-Dossier → `← Alle Konflikte`*) bei exakt 1 Core-DB-Ladevorgang.
- `ruff check` & `mypy`: 0 Fehler in allen geänderten und neuen UI-/Intelligence-Modulen (alle unter McCabe `C901 <= 15`).
- `pytest`: **78/78 Tests bestanden** + End-to-End-Chromium-Klicktest gegen echten Streamlit-Server (*Themen-Dossier öffnen →*, Konflikt-Karte, Bottom-Dock *Netzwerke* & bidirektionale Physik-Konstellation mit 0 Konsolen-/JS-Fehlern).

---

## [v0.0.5-alpha] – 2026-12-26

### Hinzugefügt
- **Metadaten-Extraktion & In-Place-Backfill (`core/text_signals.py`, `pipeline/normalizer.py`):**
  - Leichtgewichtige, abhängigkeitsfreie Extraktion von `#hashtags`, URLs (inkl. `www.` sowie `t.me`/`bit.ly`), mehrsprachiger Spracherkennung (`de`, `en`, `ru`, `uk`, `ar`, `fa`, `he`, `fr`, `es`, `tr`, `pl`, `zh`, `ja`, `ko`), PII-freien Themen-Schlüsselbegriffen, Konfliktfeld-Klassifikation und Copy-Paste-Fingerprinting.
  - YouTube- und Reddit-Normalizer befüllen ab sofort `lang`, `hashtags`, `urls` sowie `video_published_at`; `backfill_post_metadata` reichert bestehende Neon-Posts ohne Datenbank-Reset an.
- **Politische & zielübergreifende Koordinations-Signale (`analyzers/coordination_signals.py`):**
  - `cross_target_duplicate` (*Zielübergreifendes Copy-Paste*): Erkennt identische substanzielle Texte (`>= 30 Zeichen`) über mehrere Videos/Subreddits hinweg inkl. neuer Kampagnen-Kanten.
  - `rapid_upload_swarm` (*Schnell-Schwarm nach Upload*): Erkennt koordinierte Kommentar-Schwärme innerhalb von 5 Min. nach YouTube-Upload mit False-Positive-Guard für organische Abonnenten.
- **PII-freie Narrativ-Keywords, Konfliktfelder & Tagesverlauf (`core/intelligence/trends.py`, `analyzers/nlp_features.py`, `analyzers/network_profiler.py`):**
  - Text-/Narrativ-Cluster und Kampagnen speichern jetzt PII-freie `topic_keywords` und ein `conflict_topic` (*Ukraine / Russland*, *Nahost / Israel-Gaza*, *Iran*, *Taiwan / China*, *Innenpolitik & Medien*, *Krypto / Finanzen*).
  - Neue Tabs *Konfliktfelder & aktive Narrative* sowie *Tagesverlauf & Trend* im Lagebild (`ui/views/overview_intelligence.py`) und Abschnitt 4 im Markdown-Briefing.
- **Automatisches globales Recalibrate in CI (`.github/workflows/watchlist_scan.yml`, `main.py`, `ui/views/sources.py`):**
  - Jeder 3h-Watchlist-Scan führt am Ende automatisch `python3 main.py recalibrate` aus (inkl. optionalem `--with-nlp` / `recalibrate_with_nlp` für globales MiniLM-Clustering).

### Behoben & Verbessert
- **Neon-Dashboard-Query (`database/db_client.py`):** Spalte `lang` im `posts`-SELECT von `load_dashboard_core` ergänzt, damit Sprachanalysen im Dashboard greifen.
- **Neon-Serverless-Stabilität (`database/db_client.py`, `pipeline/runner.py`):** `run_recalibrate` schließt den DB-Pool während langer CPU-NLP-Phasen und öffnet für Schreibvorgänge eine frische Verbindung; `run_write_with_retry` sichert `upsert_accounts`, `upsert_posts` und `replace_campaigns` bei geschlossenen Idle-Sockets ab.
- **Lazy Imports (`analyzers/__init__.py`, `pipeline/__init__.py`):** Umstellung auf PEP-562-Lazy-Exports für schnelleren Start ohne unnötiges Laden von `numpy`/`rich`.

### Qualitätssicherung
- Neue Test-Suite `tests/test_data_quality_v05.py` (34/34 Unit-Tests inkl. `test_intelligence.py`, `test_scorer.py`, `test_behavior_features.py` bestanden).
- Produktiver Backfill- & Global-NLP-Lauf auf Neon (`17.795 Accounts`, `35.660 Posts`, `+32.076 Sprachen`, `12 Kampagnen`, `268 Anomalien`) erfolgreich abgeschlossen.

---

## [v0.0.4-alpha] – 2026-12-26

### Hinzugefügt
- **Automatische OSINT-Datensatz-Analyse im Lagebild (`core/intelligence/`, `ui/views/overview_intelligence.py`):**
  - **Executive Lage-Briefing:** Deterministische, filter-reaktive Auswertung mit Gesamtrisiko-Einstufung (`NIEDRIG` / `MODERAT` / `ERHÖHT` / `KRITISCH`), Daten-Konfidenz, Kampagnen-Vernetzungsgrad, Plattform-Hotspots, dominanten Taktiken (TTPs), Account-Infrastrukturprofil (Wegwerf-/Burner-Accounts, Sleeper, 24/7-Automatisierung) sowie PII-freiem Markdown-Export (`.md`).
  - **Multi-Indikator-Herkunftsanalyse (`core/intelligence/origin.py`):** Länder-Überrepräsentation (**Lift vs. Baseline**), 24h-UTC-Aktivitäts- & Schlafphasen-Analyse mit Zeitzonen-Korridor und **Geo-Zeit-Diskrepanz-Erkennung**, Sprach-/Unicode-Obfuskations-Abgleich, monatliche Account-Erstellungskohorten (inkl. Batch-Registrierungs-Erkennung) sowie Kampagnen-Herkunftsmix (konzentriert vs. international verteilt).
  - **Ziele- & Motiv-Analyse (`core/intelligence/goals.py`):** Automatische Zuordnung auffälliger Accounts in 5 Motiv-Kategorien (*Finanz-/Krypto-Scam & Phishing*, *Narrativ-Steuerung & Astroturfing*, *Reichweiten-Hijacking & Clickbait*, *Engagement- & Reichweiten-Farming*, *Infrastruktur- & Schläfer-Bestand*), Ranking der meistbetroffenen Ziele, zielübergreifende Accounts, Top-Hashtags sowie automatisch entschärfte Ziel-Domains (Defanging, inkl. schemaloser URLs wie `t.me/…` oder `bit.ly/…`).
- **Gecachte Intelligence-Briefings & Charts (`ui/cache.py`, `ui/views/overview_intelligence.py`):** Vollständig über `@register_derived_cache` + `@st.cache_resource` auf `(snapshot_version, scope_key)` gecacht, ohne ML-/LLM-Startup-Abhängigkeiten und 100 % kompatibel mit dem `PUBLIC_PRIVACY_MODE`.

### Geändert
- **Single Source of Truth für Domänen-Konstanten (`core/constants.py`):** `SIGNAL_LABELS`, `SUSPICIOUS_TLDS` und `URL_SHORTENERS` zentralisiert und in `ui/dashboard_data.py`, `analyzers/behavior_features.py` sowie `core/intelligence/` wiederverwendet.
- **README:** Version auf `v0.0.4-alpha` aktualisiert und Projektstruktur um `core/intelligence/`, `ui/views/overview_intelligence.py` und `tests/test_intelligence.py` ergänzt.

### Qualitätssicherung
- Neue Unit-Test-Suite `tests/test_intelligence.py`: 9/9 Tests bestanden (inkl. leere/unauffällige Datensätze, Länder-Lift, Reddit ohne Land, Zeitzonen-Korridor & Geo-Zeit-Diskrepanz, 24/7-Muster, Mitternachts-Ruhefenster, schemalose URLs & Filter-Scoping).
- Alle neuen und geänderten Module unter McCabe-Komplexitätsgrenze (`C901 <= 15`) und fehlerfrei per `py_compile` verifiziert.

---

## [v0.0.3-alpha] – 2026-12-14

### Performance & Architektur
- **Gemeinsamer Neon-Verbindungspool & Zero-Copy-Snapshot-Caching (`ui/cache.py`):**
  - Ein geteilter `ThreadedConnectionPool` (`@st.cache_resource`) ersetzt die bisherigen 5 separaten DB-Verbindungen pro Cache-Miss.
  - Accounts, Posts und Kampagnen werden gebündelt über `DatabaseClient.load_dashboard_core` mit 10-Minuten-TTL (`ttl=600`) geladen; abgebrochene Neon-Sockets nach Auto-Suspend werden sauber verworfen und Leseabfragen einmal automatisch wiederholt (`run_read_with_retry`).
  - Im permanenten öffentlichen Read-Only-Datenschutzmodus (`is_permanent_privacy_mode`) werden rohe Post-Texte, URLs und Profil-Bios bereits auf SQL-Ebene ausgelassen (`_text_len` bleibt für Platzhalter erhalten).
  - Gezielte Cache-Invalidierung für Watchlist- und Analyst-Label-Änderungen ohne kompletten Reload.
- **SQL-Indizes (`database/schema.sql`):** Neue Indizes auf `accounts(bot_score DESC, account_id ASC)`, `posts(published_at DESC NULLS LAST, post_id ASC)`, `posts(COALESCE(updated_at, created_at))` und `campaigns(avg_bot_score DESC, account_count DESC)`.
- **Schnellere Interaktionen & geringerer Rerun-Overhead:**
  - Doppel-Rerun beim Sidebar-Seitenwechsel über `on_change`-Callback entfernt; globale Filter laufen nicht mehr unnötig auf *Hilfe* und *Scans & Watchlist* und nutzen im ungefilterten Zustand einen `O(1)`-Fast-Path mit verzögertem `accounts_df`-Bau.
  - Länder-Erkennung (`core/geo_codes.py`) von ~300 sequenziellen Regex-Scans auf eine kombinierte Alternations-Regex + `@lru_cache(maxsize=4096)` umgestellt.
- **Kleinere Browser-Payloads & gecachte Views:**
  - Komprimierte WebP-UI-Assets (`assets/logo_banner_ui.webp` 26,8 KB, `assets/logo_ui.webp` 11,3 KB) reduzieren den Inline-Base64-Payload pro Rerun um ~96 %.
  - Lagebild (`overview.py`), Vergleich (`compare.py`), Ermittlung (`investigation.py`) und Kampagnen-Graph (`campaigns.py`) nutzen gecachte Charts, voraggregierte Histogramm-Bins, vorberechnete Boxplot-Quartile, 200-Zeilen-Paginierung sowie gecachte CSV-/JSON-Exporte.

### Qualitätssicherung
- `ruff check .`: 0 Fehler
- `mypy .`: 0 Fehler in 64 Quelldateien
- `pytest`: 79/79 Tests bestanden (inkl. neuer Performance- & Streamlit-`AppTest`-Suite `tests/test_dashboard_performance.py`)

---

## [v0.0.2-alpha] – 2026-12-04

### Hinzugefügt
- **Public Privacy Mode & Compliance:** Automatische Pseudonymisierung von Account-Handles, Ausblenden von Post-Texten sowie Deaktivierung von Rohdaten-Exporten in öffentlichen/schreibgeschützten Ansichten (`PUBLIC_PRIVACY_MODE`, `READ_ONLY`).
- **30-Tage-TTL-Purge:** Automatisches Entfernen abgelaufener Posts, verwaister Kampagnen und Accounts (`purge-expired`, ausgerichtet an DSGVO-Speicherbegrenzung und API-Caching-Regeln).
- **Neutralisierte Taxonomie-Begriffe** in Analyse- und UI-Ausgaben.
- **README:** Anzeige der aktuellen Version (`v0.0.2-alpha`) inkl. Verlinkung auf dieses Changelog.

### Geändert
- **Weltkarte:** Standard-Fokus im Lagebild auf alle Accounts (`Bot-Score >= 0`) angepasst.
- **Clean-Code-Refactoring & Modularisierung (ohne Funktionsänderung):**
  - `collectors/reddit_collector.py` in `collectors/reddit_arctic_shift.py` und `collectors/reddit_samples.py` aufgeteilt; `fetch_subreddit`, `_fetch_paginated_comments` und `_assemble_payload` unter McCabe-Grenze (`C901 <= 15`) zerlegt.
  - `collectors/x_collector.py` um `collectors/x_samples.py` entschlackt; GraphQL-Normalizer in `collectors/x_scraper.py` über dedizierte Feld-Helfer vereinfacht.
  - `database/db_client.py` in `database/watchlist_mixin.py` und `database/maintenance_mixin.py` strukturiert (`DatabaseClient` bleibt als 100 % kompatible Fassade erhalten).
  - Gemeinsame Behavior-/Scoring-/Campaign-Stufe in `pipeline/runner.py` (`_run_behavior_scoring_and_campaigns`) für `run_analyze_files` und `run_recalibrate` extrahiert.
  - `extract_temporal_features` (`analyzers/behavior_features.py`), `_scan_single_watchlist_item` (`main.py`) sowie `ui/sidebar.py`, `ui/views/investigation.py` und `ui/views/sources.py` in kleinere, klar getrennte Helfer zerlegt.
  - Duplizierte Helfer (`redact_api_key` in `core/text.py`, `is_default_x_avatar` in `collectors/x_source.py`) zentralisiert und `testpaths = ["tests"]` in `pyproject.toml` ergänzt.

### Qualitätssicherung
- `ruff check .`: 0 Fehler
- `mypy .`: 0 Fehler in 62 Quelldateien
- `pytest`: 71/71 Tests bestanden

---

## [v0.0.1-alpha] – 2026-12-03

### Hinzugefügt
- **Plattformübergreifende OSINT-Pipeline:** Datenerfassung für **YouTube** (Data API v3), **X (Twitter)** (API v2, Playwright-Session & Demo-Fallback) und **Reddit** (PRAW & Arctic Shift API) inkl. Batch-Upsert nach **Neon PostgreSQL**.
- **Lokale KI/NLP- & Verhaltensanalyse:** MiniLM-Embeddings, DBSCAN- & Narrativ-Clustering, zeitliche Entropie/24h-Schlafphasen, Cross-Target-Ko-Aktivität, NetworkX-Kampagnenerkennung, IsolationForest-Anomalien und Active-Learning-Kalibrierung.
- **Interaktives Streamlit-Dashboard:** 5 Arbeitsbereiche (Lagebild mit Weltkarte, Vergleich, Ermittlung mit Explainable-AI-Dossier, Kampagnen-Graph, Quellen & Watchlist) sowie Hilfe-/Methodik-Bereich und Willkommens-Popup.
- **Gestaffelter Scanplan & CI:** Automatisierter 3-Stunden-GitHub-Actions-Workflow (`watchlist_scan.yml`) mit `--due-only`, `--exclude-platform`, `force_all`-Trigger, Paginierung über bereits bekannte Kommentare sowie Read-Only-/Admin-Zugriffsschutz.

[v0.0.5-alpha]: https://github.com/andreasvogt3/botdetec/releases/tag/v0.0.5-alpha
[v0.0.4-alpha]: https://github.com/andreasvogt3/botdetec/releases/tag/v0.0.4-alpha
[v0.0.3-alpha]: https://github.com/andreasvogt3/botdetec/releases/tag/v0.0.3-alpha
[v0.0.2-alpha]: https://github.com/andreasvogt3/botdetec/releases/tag/v0.0.2-alpha
[v0.0.1-alpha]: https://github.com/andreasvogt3/botdetec/tree/release/v.0.0.1-alpha
