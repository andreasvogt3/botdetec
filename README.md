<p align="center">
  <img src="assets/logo_banner.png" alt="Bot Detector — DETECT • ANALYZE • OSINT" width="720" />
</p>

<h1 align="center">Bot Detector — DETECT • ANALYZE • OSINT (<code>botdetec</code>)</h1>

<p align="center">
  Modulare OSINT- &amp; Threat-Intelligence-Plattform zur Erkennung koordinierter Bots, Spam-Netzwerke und Kampagnen auf <strong>YouTube</strong>, <strong>X (Twitter)</strong> und <strong>Reddit</strong> — mit lokaler KI/NLP-Analyse, interaktiver Weltkarte, plattformübergreifendem Benchmarking und <strong>PostgreSQL</strong> (z. B. Aiven / Neon).
</p>

<p align="center">
  <strong>🌐 Live-Dashboard:</strong> <a href="https://botdetec.streamlit.app/"><strong>https://botdetec.streamlit.app/</strong></a><br />
  <sub>Version <code>v0.0.6-alpha</code> (<a href="CHANGELOG.md">Changelog</a>) · Öffentliche Instanz im Read-Only-Modus · Automatisch befüllt über GitHub Actions · Vollständig selbst hostbar für eigene Ziele</sub>
</p>

---

## Inhaltsverzeichnis

1. [Live-Instanz, Scanplan & Konflikt-Watchlist](#live-instanz-scanplan--konflikt-watchlist)
2. [Selbst hosten & eigene Ziele scannen](#selbst-hosten--eigene-ziele-scannen)
3. [Funktionen im Überblick](#funktionen-im-überblick)
4. [Architektur & Projektstruktur](#architektur--projektstruktur)
5. [Schnellstart & Installation](#schnellstart--installation)
6. [Konfiguration (.env & Zugriffssteuerung)](#konfiguration-env--zugriffssteuerung)
7. [Dashboard-Anleitung (4 Arbeitsbereiche)](#dashboard-anleitung-4-arbeitsbereiche)
8. [CLI-Referenz (Kommandozeile)](#cli-referenz-kommandozeile)
9. [Methodik: Bot-Score-Vergabe, False-Positive- & Duplikat-Schutz](#methodik-bot-score-vergabe-false-positive---duplikat-schutz)

---

## Live-Instanz, Scanplan & Konflikt-Watchlist

Die öffentliche Instanz läuft unter **[https://botdetec.streamlit.app/](https://botdetec.streamlit.app/)** im **Read-Only-Modus** (alle Analysen, Weltkarte, Vergleiche, Dossiers und Kampagnen-Graphen sind frei einsehbar; Live-Scans und Watchlist-Änderungen sind öffentlich deaktiviert).

### Gestaffelter, inkrementeller Scanplan (GitHub Actions)

Die Datenerfassung für die öffentliche Instanz läuft automatisiert über [`.github/workflows/watchlist_scan.yml`](.github/workflows/watchlist_scan.yml):

- **Taktung:** Der Workflow startet **alle 3 Stunden** (`cron: "15 */3 * * *"`), scannt aber über `--due-only` **nur fällige Ziele**, deren individuelles Intervall (`config.interval_hours`) seit `last_scanned_at` abgelaufen ist. Die globale Rekalibrierung (`recalibrate`, Diff-Upsert) läuft geplant **1× täglich** im nächtlichen UTC-Fenster (`00:00–02:59 UTC`), während alte Beiträge automatisch über `purge --days 30` anhand von `created_at` bereinigt werden.
- **Prioritätsstufen (Tiers):**

| Stufe | Intervall | Umfang pro Scan | Zweck |
| :---: | :---: | :--- | :--- |
| **P1** | alle **6 Std.** | neueste 3 Videos/Threads, bis zu 200 Kommentare | Hochfrequente Leitmedien & stark umkämpfte Konflikt-Subs |
| **P2** | alle **24 Std.** | neueste 3 Videos/Threads, bis zu 100 Kommentare | Ergänzende internationale & deutschsprachige Quellen |
| **P3** | alle **7 Tage** (168 Std.) | neueste 5 Videos/Threads, bis zu 100 Kommentare | Hintergrund-Kanäle, regionale Subs & Langzeitbeobachtung |

- **Inkrementell & duplikatfrei:** Jeder Lauf liest die aktuellsten Videos/Threads erneut ein. Da alle Beiträge in PostgreSQL atomar über ihre `post_id` upserted werden (`ON CONFLICT DO UPDATE`), werden nur wirklich neue Kommentare hinzugefügt und bestehende Accounts fortlaufend aktualisiert. Aktivitätsverlauf und Labels werden pro Scan-Lauf nur einmalig vorgeladen, um Datenbank-Traffic gering zu halten.
- **X (Twitter) bewusst nur manuell:** Der geplante GitHub-Actions-Lauf überspringt X explizit (`--exclude-platform x`). X-Hashtags bleiben zwar in der Watchlist, werden aber lokal und manuell (z. B. über einen separaten Account per `python3 main.py scan-watchlist --platform x`) gescannt.
- **Konflikt-Watchlist (`scripts/seed_watchlist.py`):** Die vordefinierte Watchlist umfasst aktuell **43 Ziele** mit Schwerpunkt auf aktuellen geopolitischen Konflikten (**Iran, Israel/Gaza, Ukraine, Taiwan**):
  - **20 YouTube-Kanäle** (deutschsprachig u. a. `@tagesschau`, `@WELTNachrichtensender`, `@BILD`, `@ntv_de`, `@ZDFheute`, `@phoenix`, `@DerSpiegel`, `@TiloJung`, `@NiusLive`, `@ServusTV`, `@milgeschichte`, `@ben_ungeskriptet`; international u. a. `@AlJazeeraEnglish`, `@DWNews`, `@BBCNews`, `@i24NEWS_EN`, `@PressTV`, `@KyivIndependent`, `@CGTNEurope`, `@TaiwanPlusNews`)
  - **13 Subreddits** (`r/worldnews`, `r/UkraineWarVideoReport`, `r/ukraine`, `r/IsraelPalestine`, `r/CombatFootage`, `r/geopolitics`, `r/iran`, `r/Palestine`, `r/Israel`, `r/taiwan`, `r/China`, `r/europe`, `r/de`)
  - **10 X-Hashtags** (manuell: `#Iran`, `#Gaza`, `#Ukraine`, `#Israel`, `#Taiwan`, `#WW3`, `#IStandWithIsrael`, `#FreePalestine`, `#StandWithUkraine`, `#Novorossiya`)
- **Manueller Trigger:** Über GitHub → *Actions → Watchlist Scan → Run workflow* lässt sich die Watchlist jederzeit neu einspielen (`seed: insert` / `update`), ein Sofort-Scan aller Ziele (`force_all: true`) oder eine globale Rekalibrierung (`force_recalibrate: true` / `recalibrate_with_nlp: true`) auslösen.

---

## Selbst hosten & eigene Ziele scannen

`botdetec` ist vollständig Open Source und lässt sich in wenigen Minuten **lokal** oder als **eigene Cloud-Instanz** (z. B. Streamlit Community Cloud + kostenloser **Aiven PostgreSQL Free Tier** + eigene GitHub Actions) betreiben, um **beliebige eigene YouTube-Kanäle, Videos, Subreddits, Reddit-Threads und X-Hashtags** zu überwachen:

1. **Lokal (voller Zugriff):** Nach dem Klonen und Eintragen von `DATABASE_URL` (z. B. Aiven Free Tier, Neon oder lokales PostgreSQL) sowie `YOUTUBE_API_KEY` in `.env` startet `streamlit run app.py` ohne Sperre. Im Arbeitsbereich *Scans & Watchlist* kannst du sofort eigene Ziele scannen, eine eigene Watchlist pflegen und Accounts labeln.
2. **Eigenes öffentliches Deployment (Streamlit Cloud + GitHub Actions):**
   - Forke das Repository, verbinde es mit [share.streamlit.io](https://share.streamlit.io) und hinterlege `DATABASE_URL` sowie `YOUTUBE_API_KEY` in den Streamlit-Secrets und GitHub-Repository-Secrets.
   - Über `READ_ONLY` und `ADMIN_PASSWORD` (siehe [Konfiguration](#konfiguration-env--zugriffssteuerung)) steuerst du, ob Besucher nur lesen dürfen und du selbst dich über die Sidebar per Passwort für Live-Scans und Watchlist-Änderungen entsperren kannst.
   - Passe [`scripts/seed_watchlist.py`](scripts/seed_watchlist.py) auf deine eigenen Themen an oder pflege deine Ziele direkt über das Dashboard.

---

## Funktionen im Überblick

- **Plattform-Datenerfassung (YouTube, X & Reddit):**
  - **YouTube Data API v3:** Automatische Auflösung von Kanal-Handles (`@Kanalname`), Kanal-URLs, Channel-IDs (`UC...`) und Video-/Shorts-URLs inkl. **Shorts-Filter (> 3 Min.)**, Videolänge, Kommentaranzahl, Top-Level-Kommentaren, Antworten (Replies) sowie 50er-Batch-Kanal-Metadaten (inkl. `country`).
  - **Reddit via Arctic Shift (Live-API, kostenlos ohne Key) + optional PRAW OAuth2:** Scannt Subreddits (`r/<Subreddit>`) oder einzelne Threads (`<POST_ID>` / Thread-URL) inkl. Kommentar-Antwortbäumen, historischem Karma, Account-Alter, Default-Avatar-Status, Sleeper-Account-Erkennung und Auto-Handle-Prüfung.
  - **X API v2 (Tweepy), Playwright-Session-Collector + Sample-Fallback:** Ruft aktuelle Hashtag-Tweets inkl. Profil-Metadaten und Standort (`location`) ab. Ohne `X_BEARER_TOKEN` und ohne lokale Playwright-Session greift automatisch ein realistischer Demo-Fallback im identischen Schema (inkl. normaler Nutzer, Ironie/Gegenrede als False-Positive-Test und koordinierter Spam-Bots).
- **Lokale NLP-, Verhaltens-, ML- & Netzwerkanalyse (keine Vektoren in der DB):**
  - Lokale Satz-Embeddings (`paraphrase-multilingual-MiniLM-L12-v2`) für **Hashtag-Hijacking-Erkennung**, enges **DBSCAN-Spintax-Clustering** (`eps = 0,22`) und plattformweites **semantisches Narrativ-Clustering** (`eps = 0,38`, `>= 3` Accounts) gegen LLM-umformulierte Bots (Embeddings bleiben im RAM und werden nie in der Datenbank gespeichert).
  - Verhaltens-, Entropie- & Profilsignale: Account-Alter, numerische & auto-generierte Handles, Follower/Following-Ratio, Reddit-Karma-/Sleeper-Anomalien, Default-Avatar, Phishing-/Krypto-URLs, Unicode-Homoglyphen (ohne Emoji-Fehlalarme), zeitliche Sync-Bursts (`<= 60s`), YouTube- & Reddit-Scam-Antwortketten, **zeitliche Entropie / 24h-Schlafpausen-Analyse** (`inter_arrival_cv`, `hourly_entropy`, zirkuläre Schlafpause) sowie **zielübergreifende Ko-Aktivität** über historische Datenbank-Scans hinweg.
  - **Unsupervised ML & Human-in-the-Loop Active Learning:** Plattform-gruppierter `IsolationForest` erkennt statistische Verhaltens-Ausreißer ohne Trainingsdaten; über **Bot/Mensch-Feedback** im Account-Dossier (`account_labels`) lernt eine balancierte, erklärbare L2-`LogisticRegression` (ab `6` Bot- & `6` Mensch-Labels) und kalibriert den Score transparent mit White-Box-Faktoren.
  - **NetworkX-Kampagnenerkennung** auf Ziel-Ebene **und zielübergreifend** (`cross_target:<plattform>`) inkl. automatischer Bestimmung von **Patient Zero** (frühester Account im Netzwerk).
- **Interaktives Threat-Intelligence-Dashboard (Streamlit + Plotly):**
  - **Weltkarte der Herkunftsländer** (YouTube-Kanal-Länder & X-Profil-Standorte; Reddit stellt kein öffentliches Länderfeld bereit) mit Regionen-Fokus, Risikometriken und CSV-Export.
  - **Benchmark & Direktvergleich** auf drei Ebenen: *Kanäle, Subreddits & Hashtags*, *Videos & Reddit-Posts* sowie *Plattformen* (`YouTube`, `X`, `Reddit`).
  - **Explainable-AI-Dossier** pro Account (aufgeschlüsselte Signalgewichte, ML-/Entropie-/Ko-Aktivitäts-Telemetrie, 1-Klick-Analyst-Bewertung für Active Learning, plattformspezifische KPIs inkl. Reddit-Karma, 24h-Aktivitätsprofil, zugehörige Posts & Direktlinks) und **Evidence Cards** für verdächtige Kommentare.
  - **Persistente Watchlist**, **1-Klick-ML-Rekalibrierung** des Datenbank-Bestands und geschützte **Datenbank-Reset-Werkzeuge** in PostgreSQL.

---

## Architektur & Projektstruktur

```text
botdetec/
├── assets/
│   ├── logo.png                      # Freigestelltes Rund-Emblem (Dashboard, 512x512)
│   ├── favicon.png                   # Browser-Tab-Favicon (128x128)
│   └── logo_banner.png               # Hero-Banner "DETECT • ANALYZE • OSINT" (16:9, README)
├── core/
│   ├── constants.py                  # Domänen-Konstanten, Signal-Labels, TLDs/Shortener & Schwellenwerte
│   ├── env.py                        # .env-Loader, Pfad-Konstanten & JSON-Export-Helfer
│   ├── text.py                       # Zeitstempel-, Hashtag-, Dateinamen- & API-Key-Redaction-Helfer
│   ├── text_signals.py               # Spracherkennung, Hashtag-/URL-Extraktion, Keywords & Konfliktfelder
│   ├── geo_codes.py                  # ISO-Ländercodes & Standort-Normalisierung
│   ├── console.py                    # UTF-8-sichere Rich-Konsole
│   └── intelligence/                 # Deterministische OSINT-Analyse (origin, goals, trends, briefing, report)
├── collectors/
│   ├── youtube_collector.py          # YouTube Data API v3, Kanal-/Video-Resolver & Shorts-Filter
│   ├── youtube_source.py             # YouTube-URL-/Handle-/Video-ID-Parser
│   ├── x_collector.py                # X-Quellenkette: API v2 -> Playwright -> Sample-Fallback
│   ├── x_scraper.py                  # Playwright-Collector (SearchTimeline-GraphQL, x-login)
│   ├── x_source.py                   # Leichtgewichtige X-Quellenerkennung & Avatar-Helfer
│   ├── x_samples.py                  # Deterministischer X-Demo-/Fallback-Datengenerator
│   ├── reddit_collector.py           # Reddit-Einstiegspunkt & PRAW-OAuth2-Collector
│   ├── reddit_arctic_shift.py        # Arctic Shift Public Research API Client & Normalizer
│   ├── reddit_source.py              # Leichtgewichtige Reddit-Quellenerkennung & Ziel-Parser
│   └── reddit_samples.py             # Deterministischer Reddit-Demo-/Fallback-Datengenerator
├── analyzers/
│   ├── nlp_features.py               # MiniLM-Embeddings, Hashtag-Hijacking, Spintax- & Narrativ-Cluster
│   ├── behavior_features.py          # Profilsignale, Entropie/24h-Schlafanalyse, Bursts & Ko-Aktivität
│   ├── coordination_signals.py       # Zielübergreifendes Copy-Paste & Rapid-Upload-Swarm-Erkennung
│   ├── ml_calibrator.py              # IsolationForest-Anomalie-Score & Active-Learning-Kalibrierung
│   ├── scorer.py                     # Gewichteter Bot-Score (0–100), FP-Schutz, ML-Blend & 5 Muster-Typen
│   └── network_profiler.py           # NetworkX-Kampagnenerkennung (Ziel & Cross-Target) + Patient Zero
├── pipeline/
│   ├── normalizer.py                 # Einheitliche Normalisierung & Metadaten-Backfill (YouTube, X, Reddit)
│   └── runner.py                     # Analyse- & globale Rekalibrierungs-Pipeline inkl. Rich-Auswertung
├── database/
│   ├── schema.sql                    # PostgreSQL-Schema (accounts, posts, campaigns, watchlist, account_labels)
│   ├── db_client.py                  # Pooled PostgreSQL-Client-Fassade, Retry-Logik & Batch-Upserts
│   ├── watchlist_mixin.py            # Watchlist-CRUD, Kanonisierung & Deduplizierung
│   └── maintenance_mixin.py          # 30-Tage-TTL-Purge (created_at), Reset, Analyst-Labels & Tabellen-Zähler
├── ui/
│   ├── access.py                     # Read-Only-Modus, Public Privacy Mode & Admin-Unlock
│   ├── cache.py                      # Gemeinsamer PostgreSQL-Pool, Zero-Copy-Snapshot- & Chart-Caching
│   ├── theme.py                      # OSINT Obsidian-Glass Design-System, Plotly-Theme & HTML-Cards
│   ├── visuals.py                    # Inline-SVG-Gauges, Sparklines, Konflikt-Brennpunkt- & Theater-Karten
│   ├── styles.css                    # Ausgelagertes Dashboard-Stylesheet
│   ├── geo.py                        # Länder-Aggregation & Konflikt-Radar-Weltkarte (Hotspots & Arcs)
│   ├── comparison.py                 # Benchmark-Engine für Kanäle, Subreddits, Hashtags, Videos & Posts
│   ├── dashboard_data.py             # DataFrame-Aufbereitung, Labels, Chips & CSV/JSON-Exporte
│   ├── sidebar.py                    # Globale Filterleiste, Watchlist-Übersicht & Filter-Engine
│   ├── dossier.py                    # Explainable-AI-Account-Dossier, 24h-Profil & Analyst-Feedback
│   ├── network_graph.py              # Interaktive Plotly-Kampagnen-Graphen
│   ├── pipeline_runner.py            # Live-Scan- & Rekalibrierungs-Ausführung aus dem Dashboard
│   └── views/
│       ├── overview.py               # Workspace: Lagebild (KPIs, Weltkarte, Risiko-Verteilung)
│       ├── overview_intelligence.py  # Automatische Lage-Analyse, Herkunfts-Vertiefung, Narrative & Trends
│       ├── compare.py                # Workspace: Plattformübergreifender Vergleich & Benchmarking
│       ├── investigation.py          # Workspace: Ermittlung (Account-Tabelle, Evidence-Feed & Dossier)
│       ├── campaigns.py              # Workspace: Koordinierte Kampagnen & Netzwerk-Graph
│       ├── sources.py                # Workspace: Quellen, Live-Scans, Watchlist, ML & Datenpflege
│       └── help.py                   # Workspace: Hilfe, Methodik & Erstbesuchs-Hinweise
├── .github/workflows/
│   └── watchlist_scan.yml            # Gestaffelter 3h-Watchlist-Scan inkl. 30d-Purge & 1x-täglichem Recalibrate
├── scripts/
│   ├── seed_watchlist.py             # Idempotenter Seed für die gestaffelte Konflikt-Watchlist
│   ├── migrate_db.py                 # Idempotente PostgreSQL-Migration (z. B. Neon -> Aiven, ON CONFLICT DO NOTHING)
│   ├── inspect_data.py               # UTF-8-sichere Rich-Inspektion für youtube_*, x_* & reddit_*.json
│   └── test_db.py                    # End-to-End-Verifikation des PostgreSQL-Schemas
├── tests/
│   ├── test_behavior_features.py     # Unit-Tests für Verhaltens-, Entropie- & Burst-Features
│   ├── test_collectors_and_geo.py    # Unit-Tests für Collectoren, Paginierung, DB-Helfer & Geo-Codes
│   ├── test_comparison.py            # Unit-Tests für plattformübergreifende Vergleichsebenen
│   ├── test_dashboard_performance.py # Unit- & Streamlit-AppTest-Suite für Caching, Pooling & UI-Performance
│   ├── test_data_quality_v05.py      # Unit-Tests für Metadaten-Backfill, Copy-Paste, Upload-Swarm & Trends
│   ├── test_db_migration_and_efficiency.py # Unit-Tests für DB-Migration, TTL-Purge, Diff-Upserts & Quota-Fehler
│   ├── test_intelligence.py          # Unit-Tests für OSINT-Datensatz-Analyse, Lift, UTC-Korridor & Motive
│   ├── test_main_and_app_helpers.py  # Unit-Tests für CLI-, Normalizer- & Dashboard-Helfer
│   ├── test_network_profiler.py      # Unit-Tests für NetworkX-Kampagnenerkennung & Patient Zero
│   ├── test_reddit_collector.py      # Unit-Tests für Reddit/Arctic-Shift-Parser & Pipeline
│   ├── test_scorer.py                # Unit-Tests für Bot-Score, FP-Gates & Typ-Klassifikation
│   ├── test_sota_analyzers.py        # Unit-Tests für Narrativ-Cluster, Entropie, Ko-Aktivität & ML
│   ├── test_theater_ui_v06.py        # Unit-Tests für Theater-Command-Konflikt-Telemetrie & Inline-SVG-Visuals
│   └── test_x_scraper.py             # Unit-Tests für SearchTimeline-GraphQL-Parser & Pipeline
├── data/
│   └── raw/                          # Lokale Rohdaten-Exporte (*.json, über .gitignore ausgeschlossen)
├── .streamlit/
│   └── config.toml                   # Obsidian Dark Theme & minimal Toolbar
├── app.py                            # Streamlit Threat-Intelligence Dashboard (ohne ML-Startlast)
├── main.py                           # Zentraler CLI-Einstiegspunkt (inkl. recalibrate & purge)
├── CHANGELOG.md                      # Versionshistorie (Keep a Changelog)
├── pyproject.toml                    # Ruff-, Mypy- & Pytest-Konfiguration
├── requirements.txt                  # Python-Abhängigkeiten
└── .env.example                      # Vorlage für Umgebungsvariablen
```

---

## Schnellstart & Installation

### Voraussetzungen

- **Python 3.10 – 3.12**
- Eine **PostgreSQL**-Datenbank — empfohlen: kostenloser **Aiven for PostgreSQL Free Tier** (1 GB Storage, 1 GB RAM, kein 5-GB-Egress-Cap); alternativ Neon oder selbst gehostetes PostgreSQL
- Für **YouTube:** Ein **YouTube Data API v3 Key** (Google Cloud Console)
- Für **Reddit:** **Kein API-Key nötig** — nutzt standardmäßig die kostenlose, öffentliche **Arctic Shift Forschungs-API** (optional: eigene OAuth2-Credentials)
- Für **X (optional):** **X API v2 Bearer Token** oder lokale Playwright-Session (ohne Konfiguration greift automatisch der Demo-Fallback)

### 1. Repository klonen & virtuelle Umgebung erstellen

**Linux / macOS:**
```bash
git clone https://github.com/andreasvogt3/botdetec.git
cd botdetec
python3 -m venv .venv
source .venv/bin/activate
```

**Windows (PowerShell):**
```powershell
git clone https://github.com/andreasvogt3/botdetec.git
cd botdetec
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 2. Abhängigkeiten installieren

```bash
pip install --upgrade pip
# Optional auf Rechnern ohne NVIDIA-GPU (kleinerer Download):
# pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
```

### 3. Umgebungsvariablen konfigurieren & PostgreSQL-Schema anwenden

```bash
cp .env.example .env
# Danach .env bearbeiten und DATABASE_URL (z. B. Aiven Service URI) sowie YOUTUBE_API_KEY eintragen
```

Schema einmalig auf der Datenbank anwenden & Verbindung testen:
```bash
python3 scripts/test_db.py
```

### 4. Dashboard starten

```bash
streamlit run app.py
```

> **Hinweis zur Startzeit:** Das Dashboard importiert beim Start bewusst **kein** PyTorch, kein `scikit-learn`, keine NLP-Modelle, kein Playwright und kein PRAW. Es liest direkt und gecacht (Core-Snapshot 60 Min., Metadaten 15 Min.) aus PostgreSQL. Live-Scans und ML-Rekalibrierungen aus der Oberfläche laufen in einem isolierten UTF-8-Subprozess.

---

## Konfiguration (`.env` & Zugriffssteuerung)

Kopiere `.env.example` nach `.env` (`.env` wird niemals nach Git committed) oder hinterlege die Werte bei Streamlit Community Cloud unter *Settings → Secrets*:

| Variable | Pflicht | Beschreibung |
| :--- | :---: | :--- |
| `DATABASE_URL` | Ja | PostgreSQL Connection String, z. B. Aiven Service URI (`postgres://...?sslmode=require`) oder Neon |
| `SOURCE_DATABASE_URL` | Optional | Quell-Datenbank-URL für einmalige Migrationen mit `scripts/migrate_db.py` (z. B. direkte Neon-URL ohne `-pooler`) |
| `YOUTUBE_API_KEY` | Für YouTube | YouTube Data API v3 Schlüssel aus der Google Cloud Console (`AIza…`) |
| `READ_ONLY` | Optional | `true` sperrt alle Schreibaktionen (Live-Scans, Watchlist-Edits, Feedback-Labels, Danger Zone) komplett — ideal für öffentliche Dashboards |
| `ADMIN_PASSWORD` | Optional | Wenn gesetzt (und `READ_ONLY` nicht `true`), bleibt das Dashboard für Besucher gesperrt, lässt sich aber in der Sidebar per Passwort für eigene Live-Scans & Watchlist-Edits entsperren |
| `REDDIT_DATA_SOURCE` | Optional | Reddit-Quelle: `auto` (Standard: OAuth2 → Arctic Shift Live-API), `arctic_shift`, `api` oder `sample` |
| `REDDIT_CLIENT_ID` | Optional | Optionale Reddit OAuth2 Client-ID (ohne Credentials nutzt `botdetec` automatisch Arctic Shift) |
| `REDDIT_CLIENT_SECRET` | Optional | Optionales Reddit OAuth2 Client-Secret |
| `REDDIT_USER_AGENT` | Optional | User-Agent für Reddit-/Arctic-Shift-Anfragen (Standard: `botdetec/1.0 (OSINT research)`) |
| `X_DATA_SOURCE` | Optional | X-Datenquelle: `auto` (Standard), `api`, `playwright` oder `sample` |
| `X_BEARER_TOKEN` | Optional | X API v2 Bearer Token (pay-per-use) |
| `X_SESSION_FILE` | Optional | Pfad zur lokalen Playwright-Session (Standard: `data/x_session.json`, gitignored) |

### Reddit-Datenquellen

Bei `REDDIT_DATA_SOURCE=auto` gilt folgende Reihenfolge:

1. **Reddit OAuth2 API (PRAW):** wenn `REDDIT_CLIENT_ID` und `REDDIT_CLIENT_SECRET` gesetzt sind.
2. **Arctic Shift (Live-API):** kostenlose, öffentliche Open-Source-Forschungs-API (`arctic-shift.photon-reddit.com`) — liefert echte, aktuelle Subreddit-Threads, Kommentar-Bäume sowie historisches Karma und Account-Alter **ohne API-Key und ohne Login** (`source: "arctic_shift"`).
3. **Demo-Fallback:** nur bei explizitem `--sample` bzw. `REDDIT_DATA_SOURCE=sample`.

### X-Datenquellen

Bei `X_DATA_SOURCE=auto` gilt folgende Reihenfolge:

1. **X API v2:** wenn `X_BEARER_TOKEN` gesetzt ist.
2. **Playwright-Session:** wenn `X_SESSION_FILE` existiert (`source: "playwright_scraper"`).
3. **Demo-Fallback:** realistische Beispieldaten (`source: "sample_fallback"`) – im Dashboard als *Demo-Fallback* gekennzeichnet.

Playwright-Session einmalig einrichten (optional):

```bash
python3 -m playwright install chromium
python3 main.py x-login          # Browser öffnet sich -> manuell einloggen -> [Enter] im Terminal
python3 main.py fetch-x --hashtag <HASHTAG> --max 50 --source playwright
```

> **Hinweis:** `data/x_session.json` enthält Login-Cookies und darf nie geteilt oder committed werden. Der Collector stoppt bei Rate-Limits (HTTP 429), abgelaufener Session oder Verifizierungsabfragen und umgeht diese nicht.

---

## Dashboard-Anleitung (4 Arbeitsbereiche)

In der schlanken **Sidebar** findest du die Navigation über **4 Arbeitsbereiche**, direkte Schnellfilter für **Plattform** (`Alle · YT · RD · X`) und **Themen-/Konfliktfeld** sowie eingeklappte **Erweiterte Filter** (YouTube-Kanal, Video / Post / Hashtag, Mindest-Bot-Score, Bot-Typ) inkl. *Filter zurücksetzen*.

### 1. Lagebild (Konflikt-Kommandozentrale & Themen-Dossier)
- **Top-Themen-Filterleiste & 4 Executive-KPIs:** Direkter 1-Klick-Wechsel zwischen allen geopolitischen/thematischen Konfliktfeldern, pulsierender Lage-Status, Trend-Delta und dominierendes Konfliktfeld.
- **Global Conflict Radar & Konflikt-Brennpunkte:** Links die umschaltbare Hauptansicht (*Konflikt-Radar-Weltkarte* mit pulsierenden Hotspot-Ringen & Telemetrie-Verbindungen, *Tagesverlauf*, *Konflikt-Ranking*, *Konflikt × Plattform Matrix*); rechts **Konflikt-Brennpunkt-Karten** mit 14-Tage-Sparklines, Plattform-Split (`YT/X/RD`), Keywords und 1-Klick-Fokus ins Themen-Dossier; darunter **Aktive Narrative Pulse-Karten** mit Mini-Gauges.
- **Dediziertes Konflikt- & Themen-Dossier:** Bei Auswahl eines Konfliktfelds erscheint der Theater-Header mit **Radial-Bedrohungs-Gauge (0–100)**, leuchtendem **Narrativ- & Motiv-Fluss (`Sankey`)** und **24h-UTC Aktivitäts-Radar (Polar-Uhr)**.
- **4 flache Detail-Tabs:** *Herkunft & Zeitzonen* (Länder-Lift, 24h-UTC-Polar-Radar, Geo-Zeit-Diskrepanz & CSV), *Ziele & Motive* (Sankey-Fluss, 5 Motiv-Kategorien, betroffene Ziele, entschärfte Domains), *Risiko & Kohorten* sowie *Top-Auffälligkeiten* mit 1-Klick-Sprung ins Account-Dossier.

### 2. Netzwerke & Vergleich
- **Kampagnen-Konstellation & Konflikt × Plattform Matrix:** Leuchtender **NetworkX-/Plotly-Konstellations-Graph** mit Neon-Kanten-Halos, doppeltem Fokus-Ring um **★ Patient Zero**, Konflikt × Plattform Heatmap-Matrix, Risk-Gauge-Kampagnen-Briefing, extrahierten `topic_keywords` und Kanten-Filtern (`Alle`, `Text-Cluster`, `Narrativ-Cluster`, `Ko-Aktivität`, `Copy-Paste`, `Sync-Burst`, Antwortketten).
- **Quellen-Benchmark:** Direktvergleich auf drei Ebenen (*Kanäle, Subreddits & Hashtags*, *Videos & Reddit-Posts*, *Plattformen*) anhand einer risikocodierten Vergleichsmatrix (inkl. CSV-Export) sowie vier synchronisierter Charts (Ø Bot-Score & Bot-Rate, 100%-Typ-Mix, Box-Plot, Länder-Heatmap / 24h-UTC-Profil).

### 3. Ermittlung
- **Verdächtige Accounts & Dossier:** Kompakt-Tabelle mit Bot-Score-Fortschrittsbalken, Herkunftsland, Gruppierung und CSV-/JSON-Export. Ein Zeilenklick lädt direkt darunter das **Explainable-AI-Dossier** (alle ausgelösten Signale mit deutschen Klartext-Labels + Gewichtungen, ML-/Entropie-Telemetrie, 24h-Profil `00–23 UTC` und Human-in-the-Loop-Feedback *Bot / Mensch* für Active Learning ab `6/6` Labels).
- **Verdächtige Kommentare & Posts:** Darstellung als **Evidence Cards** oder kompakte Tabelle mit Volltextsuche, Signal-Chips und CSV-Export.

### 4. System & Methodik
- **Scans & Watchlist:** Live-Scans für YouTube (inkl. Shorts-Filter), X-Hashtags und Reddit-Subreddits/-Threads, persistente Watchlist (aktiv/pausiert, Einzel- oder Komplett-Scan), 1-Klick-**ML-Kalibrierung** (`recalibrate` inkl. optionalem globalem NLP-Clustering) und eingeklappte **Danger Zone** (in öffentlichen Read-Only-Instanzen geschützt).
- **Hilfe & Methodik:** Transparente Erklärung von Projektarchitektur, allen 4 Arbeitsbereichen, Multi-Signal-Scoring, False-Positive-Deckeln und Rechenbeispielen.

---

## CLI-Referenz (Kommandozeile)

Alle Schritte lassen sich auch direkt im Terminal oder per Cronjob/Task-Scheduler ausführen:

```bash
# 1. Einzelnes YouTube-Video abrufen & mit Rich inspizieren
python3 main.py fetch-youtube --video-id <VIDEO_ID> --max 100

# 2. Neueste reguläre Videos eines YouTube-Kanals abrufen, Shorts ignorieren & direkt analysieren
python3 main.py fetch-youtube --channel "@Kanalname" --videos 5 --max 100 --exclude-shorts

# 3. X-Hashtag abrufen (X API v2 -> Playwright-Session -> Sample-Fallback)
python3 main.py fetch-x --hashtag <HASHTAG> --max 50
python3 main.py fetch-x --hashtag <HASHTAG> --max 50 --source playwright --headed
python3 main.py x-login   # einmalige manuelle Anmeldung für die Playwright-Quelle

# 4. Reddit-Subreddit oder einzelnen Thread abrufen (Arctic Shift Live-API ohne Key, optional OAuth2 oder --sample)
python3 main.py fetch-reddit --subreddit "r/<SUBREDDIT>" --posts 3 --max 50
python3 main.py fetch-reddit --post "https://www.reddit.com/r/<SUBREDDIT>/comments/<POST_ID>/" --max 100

# 5. Lokale Rohdateien aus data/raw/ analysieren & in PostgreSQL speichern
python3 main.py analyze --input data/raw/
python3 main.py analyze --input data/raw/youtube_<VIDEO_ID>.json

# 6. Watchlist-Ziele aus der Datenbank scannen (komplett, nur fällige Ziele oder plattformgefiltert)
python3 main.py scan-watchlist
python3 main.py scan-watchlist --exclude-platform x --due-only   # wie im GitHub-Actions-Cron
python3 main.py scan-watchlist --platform x                       # X-Hashtags manuell scannen
python3 main.py scan-watchlist --platform reddit

# 6b. Vordefinierte Konflikt-Watchlist einspielen (idempotent)
python3 scripts/seed_watchlist.py            # nur fehlende Ziele ergänzen
python3 scripts/seed_watchlist.py --update   # auch Intervalle/Limits bestehender Ziele aktualisieren

# 7. Bestand neu kalibrieren (Diff-Upsert: Entropie, 24h-Schlaf, Ko-Aktivität, IsolationForest & Active Learning — ohne PyTorch)
python3 main.py recalibrate
python3 main.py recalibrate --platform reddit

# 8. Datenbank bereinigen / 30-Tage-TTL-Purge (Watchlist bleibt standardmäßig erhalten)
python3 main.py purge --days 30
python3 main.py clear-db --yes
python3 main.py clear-db --yes --include-watchlist
python3 main.py clear-db --yes --target "video:<VIDEO_ID>"

# 9. Datenbank-Migration (z. B. Neon -> Aiven, idempotent per ON CONFLICT DO NOTHING)
python3 scripts/migrate_db.py --source "$SOURCE_DATABASE_URL" --target "$DATABASE_URL" --dry-run
python3 scripts/migrate_db.py --source "$SOURCE_DATABASE_URL" --target "$DATABASE_URL"
```

---

## Methodik: Bot-Score-Vergabe, False-Positive- & Duplikat-Schutz

Jeder Account erhält einen kalibrierten **Bot-Score zwischen `0` und `100`**, der im Dashboard (Arbeitsbereich *Ermittlung → Explainable-AI-Dossier*) für jeden einzelnen Account transparent aufgeschlüsselt wird. Das Verfahren kombiniert **regelbasiertes Multi-Signal-Scoring**, **semantisches Narrativ-Clustering**, **zeitliche Entropie-/Schlafpausen-Analyse**, **zielübergreifende Ko-Aktivität**, **unüberwachte ML-Anomalie-Erkennung (`IsolationForest`)** und **Human-in-the-Loop Active Learning (`LogisticRegression`)**.

### 1. Ablauf der Score-Berechnung (5 Stufen)

1. **Indikator-Prüfung & Roh-Score:** Alle ausgelösten Profil-, Inhalts-, NLP-, Entropie-, Ko-Aktivitäts- und ML-Anomalie-Signale (siehe Tabellen unten) werden zu einem Roh-Score aufsummiert (`raw_score = Summe der Gewichte`). Jedes Signal ist eindeutig als **Stark** oder **Schwach** klassifiziert.
2. **Dämpfung etablierter, organischer Accounts (`× 0,35`):** Hat ein Account höchstens **1 starkes Signal** und **keinerlei Hochrisiko-Merkmale** (keine verdächtige URL/Scam-CTA, kein numerisches Bot-Handle, kein auffälliges Follower-Verhältnis, kein Sync-Burst, keine zielübergreifende Ko-Aktivität, keine maschinelle Taktung, keine 24/7-Schlaflosigkeit, Hashtag-Hijacking `< 0,45`), wird der Roh-Score mit **`0,35`** multipliziert, sobald eine der beiden Bedingungen zutrifft:
   - Account-Alter `>= 365` Tage ohne Default-Avatar, **oder**
   - etablierter Reddit-Account (Subreddit-Moderator **oder** `>= 180` Tage alt mit `>= 500` Comment-Karma).
3. **Strenger Multi-Signal-False-Positive-Deckel:** Kein einzelnes isoliertes Merkmal (z. B. ein neuer Account, Ironie, scharfe Gegenrede, fehlende YouTube-Uploads oder ein einzelner IsolationForest-Ausreißer) kann allein einen hohen Bot-Score auslösen. Der Regel-Score wird anhand der Anzahl **starker** Signale gedeckelt (`rule_score = min(raw_score, Deckel)`):

| Anzahl starker Signale | Maximal möglicher Regel-Score | Wirkung |
| :---: | :---: | :--- |
| **0** | **20** | Bleibt immer im unauffälligen Bereich (`< 40`) |
| **1** | **35** | Bleibt unterhalb der Verdachtsschwelle (`< 40`) |
| **2** | **64** | Maximal mittleres Risiko (`40–69`), niemals Hochrisiko (`>= 70`) |
| **>= 3** | **100** | Voller Risiko-Bereich ab `70` freigeschaltet |

4. **Optionale Active-Learning-Kalibrierung (Human-in-the-Loop):** Sobald mindestens **`6` als Bot** und **`6` als Mensch** bestätigte Accounts in `account_labels` vorliegen, trainiert `MLBotCalibrator` eine L2-regularisierte, klassenbalancierte `LogisticRegression` auf einem 14-dimensionalen Feature-Vektor (standardisiert via `StandardScaler`) und mischt die ML-Bot-Wahrscheinlichkeit (`0–100 %`) kontrolliert ein:
   - `final_score = (1 - w) × rule_score + w × ml_bot_probability`
   - Das Mischgewicht `w` steigt linear von **`25 %`** (ab 12 Labels) bis maximal **`40 %`** (ab 40+ Labels).
   - **False-Positive-Garantie bleibt aktiv:** Accounts mit **`0` starken Signalen** bleiben selbst nach ML-Blending auf maximal **`35`** begrenzt.
   - **White-Box-Erklärbarkeit:** Für jeden Account werden die wichtigsten positiven/negativen Feature-Beiträge (`w_i × z_i`) direkt im Dossier ausgewiesen.
5. **Risikostufen im Dashboard:**
   - **`< 40`** (Petrol/Grün): Unauffällig
   - **`40 – 69`** (Orange): Mittleres Risiko / Auffällig
   - **`>= 70`** (Rot): Hohes Risiko / Bot-Verdacht

---

### 2. Alle Scoring-Indikatoren & Punktwerte im Detail

#### Plattformübergreifende Signale (YouTube, X & Reddit)

| Indikator-Key | Punkte | Stärke | Auslöse-Bedingung |
| :--- | :---: | :---: | :--- |
| `suspicious_url_or_scam_cta` | **+22** | Stark | Verdächtige TLD (`.xyz`, `.top`, `.click`, `.vip`, `.icu`, …), URL-Shortener (`bit.ly`, `tinyurl.com`, …), Scam-URL-Keywords (`airdrop`, `claim`, `usdt`, `wallet`, `giveaway`, …) oder typische Scam-CTAs (z. B. Wallet-Connect, Instant-Payout, WhatsApp-/Telegram-Kontaktdaten) |
| `very_young_account` | **+18** | Stark | Account-Alter `< 14` Tage *(alternativ zu `young_account`)* |
| `text_cluster_coordination` | **+18** | Stark | Mindestens 2 verschiedene Accounts posten semantisch nahezu identische / Spintax-Texte im selben Ziel (DBSCAN auf MiniLM-Embeddings mit Kosinus-Distanz `eps = 0,22`, `min_samples = 2`) |
| `scam_reply_chain` | **+16** | Stark | Teilnahme an einer YouTube- oder Reddit-Antwortkette, in der verdächtige URLs, Scam-CTAs oder Unicode-Obfuskation auftreten |
| `cross_target_coactivity` | **+16** | Stark | Zielübergreifende Ko-Aktivität über mehrere gescannte Videos, Subreddits oder Hashtags (inkl. historischer Posts) mit `>= 2` Peers oder `>= 2` zeitnah synchronen Zielen (`<= 5 Min.`) — geschützt gegen Stammzuschauer- & Einzelkanal-Fehlalarme (siehe Abschnitt 3) |
| `no_sleep_window_24h` | **+16** | Stark | Durchgehende 24/7-Aktivität ohne menschliche Schlafpause: `>= 12` Beiträge über mind. `18h` Zeitspanne, aktiv in `>= 20` von 24 UTC-Stunden und längste zirkuläre Pause (inkl. Mitternachtsübergang) `<= 2h` |
| `unicode_obfuscation` | **+15** | Stark | Unsichtbare Zero-Width-Zeichen innerhalb von Wörtern, `>= 3` mathematische Zierzeichen (Fancy-Font) oder gemischte Schriftsysteme (z. B. Latein + Kyrillisch) im selben Wort — **ausdrücklich ohne** Fehlalarme bei Emojis (ZWJ) oder rein kyrillischen Texten |
| `numeric_handle` | **+14** | Stark | Typisches Bot-Präfix mit Ziffern (`user_`, `crypto_`, `wallet_`, `trader_`, …), `>= 5` angehängte Ziffern, `>= 4` angehängte Ziffern bei `>= 30 %` Ziffernanteil oder `>= 6` Ziffern bei `>= 45 %` Ziffernanteil |
| `temporal_sync_burst` | **+14** | Stark | Zeitlich synchrones Posten innerhalb von `<= 60` Sekunden mit `>= 2` anderen Accounts im selben Text-Cluster, mit `>= 2` gemeinsamen Hashtags, beidseitigen Scam-URLs/CTAs oder im selben Antwort-Thread |
| `narrative_cluster_coordination` | **+14** | Stark | Plattformweites semantisches Narrativ-Cluster gegen LLM-Paraphrasen: `>= 3` verschiedene Accounts teilen dieselbe Kernbotschaft (DBSCAN `eps = 0,38`, Textlänge `>= 28` Zeichen, Ø Kosinus-Ähnlichkeit `>= 0,62`) *(greift alternativ, wenn `text_cluster_coordination` nicht auslöst)* |
| `regular_posting_cadence` | **+14** | Stark | Maschinell regelmäßige Posting-Taktung (Cron-Muster): `>= 4` Zeitstempel mit Variationskoeffizient `CV <= 0,18` der positiven Posting-Intervalle bei Median-Abstand `10s – 24h` |
| `young_account` | **+10** | Stark | Account-Alter `14` bis `< 30` Tage *(greift nur, wenn `very_young_account` nicht aktiv ist)* |
| `ml_anomaly_outlier` | **+10** | **Schwach** | Unüberwachter `IsolationForest`-Ausreißer innerhalb der Plattform-Kohorte (`>= 15` Accounts, `contamination = 0,12`, `decision < 0` und Anomalie-Score `>= 78 / 100`). Bewusst **Schwach** gewichtet, damit das Multi-Signal-FP-Gate nie umgangen wird |

#### X-spezifische Signale

| Indikator-Key | Punkte | Stärke | Auslöse-Bedingung |
| :--- | :---: | :---: | :--- |
| `hashtag_hijacking` | **+18** | Stark | Semantischer Hashtag-Hijacking-Score `>= 0,50` (geringe Ähnlichkeit zwischen Text und Ziel-Hashtag kombiniert mit hoher thematischer Streuung der Hashtags) |
| `suspicious_follow_ratio` | **+16** | Stark | `following >= 200` und Verhältnis `followers / following < 0,05` |
| `default_avatar` | **+14** | Stark | Standard-Profilbild (Default-Avatar) auf X aktiv |
| `moderate_hashtag_hijacking` | **+10** | Stark | Hijacking-Score `0,35` bis `< 0,50` bei gleichzeitig `>= 4` Hashtags *(nur wenn `hashtag_hijacking` nicht greift)* |
| `hashtag_stuffing` | **+10** | Stark | `>= 5` Hashtags in einem Post bei semantischer Heterogenität `>= 0,45` |

#### YouTube-spezifische Signale

> Alle reinen YouTube-Kanal-Signale sind bewusst **Schwach** gewichtet, da die große Mehrheit echter Zuschauer keine eigenen Videos hochlädt.

| Indikator-Key | Punkte | Stärke | Auslöse-Bedingung |
| :--- | :---: | :---: | :--- |
| `yt_burner_channel` | **+12** | Schwach | Kanal `< 60` Tage alt, `0` eigene Videos und versteckte oder `<= 5` Abonnenten |
| `yt_zero_videos_hidden_subs` | **+10** | Schwach | `0` eigene Videos und versteckte Abonnentenzahl *(alternativ zu `yt_burner_channel`)* |
| `yt_zero_videos_only` | **+4** | Schwach | `0` eigene Videos *(alternativ zu den beiden oberen Signalen)* |

#### Reddit-spezifische Signale

| Indikator-Key | Punkte | Stärke | Auslöse-Bedingung |
| :--- | :---: | :---: | :--- |
| `reddit_low_karma_new` | **+16** | Stark | Account `< 30` Tage alt mit minimalem/negativem Gesamt-Karma (`<= 10`) |
| `reddit_sleeper_account` | **+12** | Schwach | Möglicher Sleeper-Account (`>= 180` Tage alt, aber `<= 25` Gesamt-Karma) *(alternativ zu `reddit_low_karma_new`)* |
| `reddit_auto_handle` | **+10** | Schwach | Auto-generiertes Reddit-Standard-Handle (`Wort-Wort-1234`) — **entfällt** für etablierte Nutzer (`>= 180` Tage & `>= 500` Comment-Karma oder Moderator) |
| `default_avatar` | **+8** | Schwach | Standard-Snoo-Avatar — **entfällt** ebenfalls für etablierte Reddit-Nutzer |

---

### 3. Erweiterte State-of-the-Art-Erkennungsmodule im Überblick

- **Zielübergreifende Ko-Aktivität (`Cross-Target Co-Activity`) & False-Positive-Schutz:**
  - Vergleicht Account-Auftritte über alle gespeicherten Ziele einer Plattform in PostgreSQL (`posts` + aktueller Scan).
  - **YouTube (strenger Einzelkanal-FP-Schutz):** Zwei Accounts werden nur verknüpft, wenn sie über `>= 2` **verschiedene Kanäle** (`source_channel_id`) hinweg gemeinsam auftreten **oder** über `>= 3` Videos innerhalb von `<= 120` Sekunden synchron posten. Stammzuschauer oder Diskutanten unter Videos desselben Creators werden bewusst **nicht** markiert.
  - **X & Reddit:** Zwei Accounts werden verknüpft, wenn sie in `>= 2` gemeinsamen Zielen innerhalb von `<= 5` Minuten synchron auftreten **oder** in `>= 3` verschiedenen Zielen ko-auftreten.
  - Verbundene Gruppen ab `>= 3` Accounts (`Ø Score >= 35`) erscheinen im Arbeitsbereich *Kampagnen* als plattformweite **`cross_target:<plattform>`**-Kampagne.
- **Semantisches Narrativ-Clustering (gegen LLM-umformulierte Bots):**
  - Nutzt die bereits einmalig pro Plattform im RAM berechneten, L2-normalisierten MiniLM-Embeddings ohne Zusatz-Rechenzeit für ein zweites, breiteres Clustering (`eps = 0,38`, mindestens `3` Accounts, Mindesttextlänge `28` Zeichen, mittlere paarweise Kosinus-Ähnlichkeit `>= 0,62`).
  - Dadurch werden auch koordinierte Kampagnen erkannt, bei denen jeder Bot denselben politischen oder kommerziellen Talking-Point individuell per LLM umschreibt.
- **Zeitliche Entropie & 24h-Schlafpausen-Analyse:**
  - Berechnet aus allen gespeicherten Zeitstempeln eines Accounts den Variationskoeffizienten der Posting-Intervalle (`inter_arrival_cv`), die normierte 24h-Shannon-Entropie (`hourly_entropy ∈ [0, 1]`) und die längste zusammenhängende Inaktivitätslücke auf dem zirkulären 24h-Kreis (`max_sleep_gap_hours`, inkl. Übergang 23 → 00 Uhr UTC).
- **Unsupervised ML (`IsolationForest`) & Human-in-the-Loop Active Learning:**
  - **Ohne Trainingsdaten:** Plattform-gruppierter `IsolationForest` (`100` Bäume, `14` standardisierte Features) vergibt einen `0–100`-Anomalie-Score pro Account und markiert statistische Ausreißer (`>= 78 / 100`) als schwaches Zusatzsignal.
  - **Mit Analyst-Feedback:** Über die Buttons *Als Bot bestätigen* / *Als Mensch markieren* im Dossier wächst der Trainingsbestand in `account_labels`. Mit `python3 main.py recalibrate` (oder per 1-Klick unter *Scans & Watchlist*) werden alle Scores, Anomalien und Active-Learning-Gewichte in wenigen Sekunden ohne PyTorch-Neuladen aktualisiert.

---

### 4. Zuordnung der 5 Bot-Typen

Ein Account wird erst als Bot-Typ klassifiziert, wenn **`Bot-Score >= 45`** **und** mindestens **`2` starke Signale** vorliegen (andernfalls immer **`Unauffällig`**). Die Zuweisung erfolgt in fester Prioritätsreihenfolge:

1. **`Krypto/Phishing-Spam`** — Scam-CTA erkannt **oder** verdächtige URL in Kombination mit Hashtag-Hijacking (`>= 0,45`) bzw. einer Scam-Antwortkette.
2. **`Klick-Bait/Malware`** — Verdächtige URL, Unicode-Obfuskation oder Teilnahme an einer Scam-Antwortkette.
3. **`Koordinierte Kampagne / Astroturfing`** — Multi-Account-Text-Cluster, semantisches Narrativ-Cluster oder zielübergreifende Ko-Aktivität.
4. **`Engagement-Farming`** — Auffälliges Follower/Following-Verhältnis, zeitlicher Sync-Burst, maschinelle Taktung (`regular_posting_cadence`) oder 24/7-Aktivität ohne Schlafpause (`no_sleep_window_24h`).
5. **`Unauffällig`** — Alle übrigen Accounts unterhalb der Schwelle.

---

### 5. Rechenbeispiele

- **Regulärer Zuschauer (YouTube):** 3 Jahre alter Account, eigenes Profilbild, 0 eigene Videos, sachlicher Kommentar unter mehreren Videos desselben Kanals → `+4` (`yt_zero_videos_only`, Schwach), Ko-Aktivitäts-FP-Schutz verhindert Fehlalarm auf Einzelkanal, `0` starke Signale → organische Dämpfung `4 × 0,35` = **`1,4` (`Unauffällig`)**.
- **Neuer, aber harmloser Nutzer (Reddit):** 5 Tage altes Konto (`+18`), auto-generiertes Handle (`+10`), Standard-Avatar (`+8`), normales Karma und normaler Kommentar → `1` starkes Signal, Roh-Score `36` → Multi-Signal-Deckel greift bei `35` → **`35,0` (`Unauffällig`)**.
- **LLM-Astroturfing-Bot ohne identischen Text:** 10 Tage alt (`+18`), semantisches Narrativ-Cluster über 4 Accounts (`+14`), zielübergreifende Ko-Aktivität über 3 Subreddits (`+16`), maschinelle Cron-Taktung (`+14`), IsolationForest-Ausreißer (`+10`) → `4` starke Signale, kein Deckel, Roh-Score `72` → **`72,0` (`Koordinierte Kampagne / Astroturfing`)**.
- **Koordinierter Spam-Bot:** 2 Tage alt (`+18`), numerisches Handle (`+14`), Scam-URL (`+22`), DBSCAN-Text-Cluster (`+18`), Sync-Burst (`+14`) → `5` starke Signale, kein Deckel, Roh-Score `86` → **`86,0` (`Krypto/Phishing-Spam`)**.

---

### 6. Duplikat-Schutz & Datensparsamkeit

- **Automatischer Duplikat-Schutz in PostgreSQL:**
  - `accounts`, `posts` und `account_labels` nutzen Primärschlüssel bzw. `UNIQUE`-Constraints mit atomarem `ON CONFLICT DO UPDATE` (Upsert).
  - `campaigns` werden pro analysiertem `target_context` (inkl. `cross_target:<plattform>`) transaktional ersetzt.
  - `watchlist` normalisiert YouTube-URLs/Handles, X-Hashtags und Reddit-Subreddits/-Threads case-insensitiv, sodass dasselbe Ziel niemals doppelt angelegt wird.
- **Datensparsamkeit:** Roh-Embeddings werden ausschließlich im lokalen Arbeitsspeicher berechnet und nie in der Datenbank gespeichert; lokale JSON-Rohdaten (`data/raw/*.json`), `.env` und `data/x_session.json` bleiben über `.gitignore` geschützt.
