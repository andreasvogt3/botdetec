<p align="center">
  <img src="assets/logo.png" alt="Bot Detector — DETECT • ANALYZE • OSINT" width="220" />
</p>

<h1 align="center">Bot Detector — DETECT • ANALYZE • OSINT (<code>botdetec</code>)</h1>

<p align="center">
  Modulare OSINT- &amp; Threat-Intelligence-Plattform zur Erkennung koordinierter Bots, Spam-Netzwerke und Kampagnen auf <strong>YouTube</strong> und <strong>X (Twitter)</strong> — mit lokaler KI/NLP-Analyse, interaktiver Weltkarte, Kanal-/Video-Benchmarking und <strong>Neon PostgreSQL</strong>.
</p>

---

## Inhaltsverzeichnis

1. [Funktionen im Überblick](#funktionen-im-überblick)
2. [Architektur & Projektstruktur](#architektur--projektstruktur)
3. [Schnellstart & Installation](#schnellstart--installation)
4. [Konfiguration (.env)](#konfiguration-env)
5. [Dashboard-Anleitung (5 Arbeitsbereiche)](#dashboard-anleitung-5-arbeitsbereiche)
6. [CLI-Referenz (Kommandozeile)](#cli-referenz-kommandozeile)
7. [Methodik: Scoring, False-Positive- & Duplikat-Schutz](#methodik-scoring-false-positive---duplikat-schutz)

---

## Funktionen im Überblick

- **YouTube- & X-Datenerfassung:**
  - **YouTube Data API v3:** Automatische Auflösung von Kanal-Handles (`@Kanalname`), Kanal-URLs, Channel-IDs (`UC...`) und Video-/Shorts-URLs inkl. **Shorts-Filter (> 3 Min.)**, Videolänge, Kommentaranzahl, Top-Level-Kommentaren, Antworten (Replies) sowie 50er-Batch-Kanal-Metadaten (inkl. `country`).
  - **X API v2 (Tweepy), Playwright-Session-Collector + Sample-Fallback:** Ruft aktuelle Hashtag-Tweets inkl. Profil-Metadaten und Standort (`location`) ab. Ist kein `X_BEARER_TOKEN` hinterlegt, erzeugt der Collector automatisch realistische Testdaten im identischen Schema (inkl. normaler Nutzer, Ironie/Gegenrede als False-Positive-Test und koordinierter Krypto-Bots).
- **Lokale NLP-, Verhaltens- & Netzwerkanalyse (keine Vektoren in der DB):**
  - Lokale Satz-Embeddings (`paraphrase-multilingual-MiniLM-L12-v2`) für **Hashtag-Hijacking-Erkennung** und **DBSCAN-Spintax-Clustering** (Embeddings bleiben im RAM und werden nicht in Neon gespeichert).
  - Verhaltens- & Profilsignale: Account-Alter, numerische Handles, Follower/Following-Ratio, Default-Avatar, Phishing-/Krypto-URLs, Unicode-Homoglyphen (ohne Emoji-Fehlalarme), zeitliche Sync-Bursts (`<= 60s`) und YouTube-Scam-Antwortketten.
  - **NetworkX-Kampagnenerkennung** inkl. automatischer Bestimmung von **Patient Zero** (frühester Account im Netzwerk).
- **Interaktives Threat-Intelligence-Dashboard (Streamlit + Plotly):**
  - **Weltkarte der Herkunftsländer** (YouTube-Länder & X-Standorte) mit Regionen-Fokus, Risikometriken und CSV-Export.
  - **Benchmark & Direktvergleich** einzelner YouTube-Kanäle, Videos, X-Hashtags oder Plattformen.
  - **Explainable-AI-Dossier** pro Account (aufgeschlüsselte Signalgewichte, 24h-Aktivitätsprofil, zugehörige Posts) und **Evidence Cards** für verdächtige Kommentare.
  - **Persistente Watchlist** und geschützte **Datenbank-Reset-Werkzeuge** in Neon PostgreSQL.

---

## Architektur & Projektstruktur

```text
botdetec/
├── assets/
│   ├── logo.png                # Freigestelltes Rund-Emblem (Dashboard & README)
│   ├── favicon.png             # Browser-Tab-Favicon (128x128)
│   └── logo_banner.png         # Original-Banner (16:9)
├── collectors/
│   ├── youtube_collector.py    # YouTube Data API v3, Kanal-/Video-Resolver & Shorts-Filter
│   ├── x_collector.py          # X-Quellenkette: API v2 -> Playwright -> Sample-Fallback
│   ├── x_scraper.py            # Playwright-Collector (SearchTimeline-GraphQL, x-login)
│   └── x_source.py             # Leichtgewichtige Quellenerkennung (für Dashboard-Status)
├── analyzers/
│   ├── nlp_features.py         # Lokale MiniLM-Embeddings, Hashtag-Hijacking, DBSCAN-Cluster
│   ├── behavior_features.py    # Account-Alter, Handles, URLs, Homoglyphen, Bursts, Reply-Chains
│   ├── scorer.py               # Gewichteter Bot-Score (0–100), FP-Schutz & 5 Bot-Typen
│   └── network_profiler.py     # NetworkX-Kampagnenerkennung & Patient-Zero-Bestimmung
├── database/
│   ├── schema.sql              # Neon-PostgreSQL-Schema (accounts, posts, campaigns, watchlist)
│   └── db_client.py            # Pooled Neon-Client, Batch-Upserts, Watchlist-CRUD & Clear/Delete
├── ui/
│   ├── theme.py                # OSINT Dark-Slate Design-System, CSS, Plotly-Theme & HTML-Cards
│   ├── geo.py                  # ISO-Ländercodes, Standort-Normalisierung & Plotly-Weltkarte
│   └── comparison.py           # Benchmark-Engine für Kanäle, Videos, Hashtags & Plattformen
├── scripts/
│   ├── inspect_data.py         # UTF-8-sichere Rich-Inspektion für youtube_*.json & x_*.json
│   └── test_db.py              # End-to-End-Verifikation des Neon-Schemas
├── data/
│   └── raw/                    # Lokale Rohdaten-Exporte (*.json, über .gitignore ausgeschlossen)
├── .streamlit/
│   └── config.toml             # Deep-Slate Dark Theme & minimal Toolbar
├── app.py                      # 5-Workspace Threat-Intelligence Dashboard (ohne ML-Startlast)
├── main.py                     # Zentraler CLI-Einstiegspunkt
├── requirements.txt            # Python-Abhängigkeiten
└── .env.example                # Vorlage für Umgebungsvariablen
```

---

## Schnellstart & Installation

### Voraussetzungen

- **Python 3.10 – 3.12**
- Eine **Neon PostgreSQL**-Datenbank (kostenloser Free-Plan reicht aus)
- Ein **YouTube Data API v3 Key** (Google Cloud Console)
- Optional: **X API v2 Bearer Token** (ohne Token läuft automatisch der Sample-Fallback)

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

### 3. Umgebungsvariablen konfigurieren & Neon-Schema anwenden

```bash
cp .env.example .env
# Danach .env bearbeiten und DATABASE_URL sowie YOUTUBE_API_KEY eintragen
```

Schema einmalig auf Neon anwenden & Verbindung testen:
```bash
python3 scripts/test_db.py
```

### 4. Dashboard starten

```bash
streamlit run app.py
```

> **Hinweis zur Startzeit:** Das Dashboard importiert beim Start bewusst **kein** PyTorch und keine NLP-Modelle. Es liest direkt und gecacht aus Neon PostgreSQL. Live-Scans aus der Oberfläche starten die Analyse-Pipeline in einem isolierten UTF-8-Subprozess.

---

## Konfiguration (`.env`)

Kopiere `.env.example` nach `.env` (`.env` wird niemals nach Git committed):

| Variable | Pflicht | Beschreibung |
| :--- | :---: | :--- |
| `DATABASE_URL` | Ja | Pooled Neon PostgreSQL Connection String (`postgresql://...?sslmode=require`) |
| `YOUTUBE_API_KEY` | Für YouTube | YouTube Data API v3 Schlüssel aus der Google Cloud Console |
| `X_BEARER_TOKEN` | Optional | X API v2 Bearer Token. Bleibt das Feld leer, nutzt `fetch-x` automatisch den Sample-Fallback |
| `X_DATA_SOURCE` | Optional | X-Datenquelle: `auto` (Standard), `api`, `playwright` oder `sample` |
| `X_SESSION_FILE` | Optional | Pfad zur Playwright-Session (Standard: `data/x_session.json`, gitignored) |

### X-Datenquellen

Bei `X_DATA_SOURCE=auto` gilt folgende Reihenfolge:

1. **X API v2:** wenn `X_BEARER_TOKEN` gesetzt ist (kostenpflichtig, pay-per-use).
2. **Playwright-Session:** wenn `X_SESSION_FILE` existiert. Der Collector öffnet die normale X-Suche in Chromium und liest die `SearchTimeline`-GraphQL-Antworten der Web-App mit (`source: "playwright_scraper"`).
3. **Demo-Fallback:** realistische Beispieldaten (`source: "sample_fallback"`) – im Dashboard als *Demo-Fallback* gekennzeichnet.

Playwright-Session einmalig einrichten:

```bash
pip install -r requirements.txt
python3 -m playwright install chromium
python3 main.py x-login          # Browser öffnet sich -> manuell einloggen -> [Enter] im Terminal
python3 main.py fetch-x --hashtag <HASHTAG> --max 50 --source playwright
```

> **Hinweis:** `data/x_session.json` enthält Login-Cookies und darf nie geteilt oder committed werden. Automatisiertes Sammeln kann gegen die Nutzungsbedingungen von X verstoßen und zu Einschränkungen des verwendeten Accounts führen – nur kleine Mengen zu Forschungszwecken abrufen. Der Collector stoppt bei Rate-Limits (HTTP 429), abgelaufener Session oder Verifizierungsabfragen und umgeht diese nicht.

---

## Dashboard-Anleitung (5 Arbeitsbereiche)

In der linken **Sidebar** findest du die Navigation, eine kompakte Live-Übersicht deiner **Watchlist** sowie **globale Filter** (Plattform, YouTube-Kanal, Video/Hashtag, Mindest-Bot-Score, Bot-Typ) inkl. *Filter zurücksetzen*.

### 1. Lagebild & Weltkarte
- **Executive KPIs:** Analysierte Accounts, Hochverdächtige (`>= 70`), erkannte Kampagnen und Ø Bot-Score.
- **Weltkarte (Herkunftsländer):** Interaktive Choropleth-Karte auf Basis öffentlicher YouTube-Länder und X-Standorte — umschaltbar nach Account-Fokus (`Auffällig >= 45`, `Hochverdächtig >= 70`, `Alle`), Farb-Metrik (`Accounts`, `Verdächtig`, `Ø Bot-Score`, `Bot-Anteil %`) und Region (`Weltweit`, `Europa`, `Nordamerika`, `Asien`) inkl. Top-Länder-Ranking und **CSV-Export**.
- **Risiko- & Typ-Verteilung** sowie **Top-5 Handlungsbedarf** mit 1-Klick-Sprung ins Account-Dossier.

### 2. Vergleich (Benchmark)
- Wähle die **Vergleichsebene**: `Videos & Hashtags`, `YouTube-Kanäle` oder `Plattformen`.
- Vergleiche beliebig viele Ziele direkt nebeneinander anhand einer **Vergleichsmatrix** (inkl. CSV-Export) und vier synchronisierten Charts:
  - **Ø Bot-Score & Bot-Rate (%)** im Gruppenvergleich
  - **Bot-Typ-Zusammensetzung (100%-Balken)**
  - **Bot-Score-Verteilung (Box-Plot)**
  - **Top-Herkunftsländer** oder **normiertes 24h-Aktivitätsprofil (UTC)**

### 3. Ermittlung (Accounts, Dossier & Kommentare)
- **Verdächtige Accounts & Dossier:** Kompakt-Tabelle mit Bot-Score-Fortschrittsbalken, Herkunftsland, Gruppierung (Bot-Typ, Kanal/Video, Land, Plattform) und CSV-/JSON-Export. Ein Klick auf eine Tabellenzeile lädt direkt darunter das **Explainable-AI-Dossier** (alle ausgelösten Signale + Gewichtungen, 24h-Profil und alle Posts des Accounts).
- **Verdächtige Kommentare & Posts:** Darstellung als **Evidence Cards** oder kompakte Tabelle mit Volltextsuche, Direktlink zum Original-Kommentar/Post, Signal-Chips und CSV-Export.

### 4. Kampagnen & Netzwerk
- Interaktiver **NetworkX-/Plotly-Graph** koordinierter Bot-Cluster.
- Kanten zeigen die Art der Koordination (`Text-Cluster`, `Sync-Burst <= 60s`, `YouTube-Antwortkette`), der früheste Account wird als **★ Patient Zero** hervorgehoben und lässt sich direkt im Dossier öffnen.

### 5. Scans, Watchlist & Datenbank-Reset
- **YouTube-Auswahl:** Kanal-Handle (`@Name`), Kanal-URL, Channel-ID oder Video-URL prüfen, **Shorts (> 3 Min.) optional ausblenden**, gewünschte Videos per Checkbox wählen und mit einem Klick abrufen & analysieren.
- **X-Hashtag-Auswahl:** Kommagetrennte Hashtags (`#<Hashtag1>, #<Hashtag2>`) sofort analysieren oder speichern. Ein Status-Hinweis zeigt die aktive X-Datenquelle (`X API`, `Playwright-Session aktiv` oder `Demo-Fallback`).
- **Gespeicherte Watchlist:** Aktiv/Inaktiv-Status umschalten, Einträge entfernen oder **alle aktiven Ziele mit einem Klick scannen**.
- **Datenbank-Verwaltung & Reset:** Nach Aktivieren der Bestätigungs-Checkbox kannst du alle Analysedaten leeren (Watchlist bleibt erhalten), einen kompletten Reset inkl. Watchlist durchführen oder gezielt ein einzelnes Video bzw. einen Hashtag entfernen.

---

## CLI-Referenz (Kommandozeile)

Alle Schritte lassen sich auch direkt im Terminal oder per Cronjob/Task-Scheduler ausführen:

```bash
# 1. Einzelnes YouTube-Video abrufen & mit Rich inspizieren
python3 main.py fetch-youtube --video-id <VIDEO_ID> --max 100

# 2. Neueste reguläre Videos eines YouTube-Kanals abrufen, Shorts ignorieren & direkt in Neon analysieren
python3 main.py fetch-youtube --channel "@Kanalname" --videos 5 --max 100 --exclude-shorts

# 3. X-Hashtag abrufen (X API v2 -> Playwright-Session -> Sample-Fallback)
python3 main.py fetch-x --hashtag <HASHTAG> --max 50
python3 main.py fetch-x --hashtag <HASHTAG> --max 50 --source playwright --headed
python3 main.py x-login   # einmalige manuelle Anmeldung für die Playwright-Quelle

# 4. Lokale Rohdateien aus data/raw/ analysieren & in Neon PostgreSQL speichern
python3 main.py analyze --input data/raw/
python3 main.py analyze --input data/raw/youtube_<VIDEO_ID>.json

# 5. Alle aktiven Watchlist-Ziele aus Neon automatisch durchlaufen
python3 main.py scan-watchlist
python3 main.py scan-watchlist --platform youtube

# 6. Datenbank bereinigen (Watchlist bleibt standardmäßig erhalten)
python3 main.py clear-db --yes
python3 main.py clear-db --yes --include-watchlist
python3 main.py clear-db --yes --target "video:<VIDEO_ID>"
```

---

## Methodik: Scoring, False-Positive- & Duplikat-Schutz

- **Strenger Multi-Signal-False-Positive-Schutz:** Ein einzelnes schwaches oder isoliertes Merkmal (z. B. ein junger Account, Ironie, scharfe politische Gegenrede oder ein einzelnes Sonderzeichen) führt niemals zu einem hohen Bot-Score:
  - `0` starke Signale → Deckel bei **20**
  - `1` starkes Signal → Deckel bei **35**
  - `2` starke Signale → Deckel bei **64**
  - `>= 3` starke Signale → bis **100** (zusätzliche Dämpfung für etablierte, organische Accounts)
- **Automatischer Duplikat-Schutz in Neon:**
  - `accounts` und `posts` nutzen `PRIMARY KEY` + `UNIQUE (platform, platform_*_id)` mit atomarem `ON CONFLICT DO UPDATE` (Upsert).
  - `campaigns` werden pro analysiertem `target_context` transaktional ersetzt.
  - `watchlist` normalisiert YouTube-URLs/Handles und X-Hashtags case-insensitiv, sodass dasselbe Ziel niemals doppelt angelegt wird.
- **Datensparsamkeit:** Roh-Embeddings werden ausschließlich im lokalen Arbeitsspeicher berechnet und nie in Neon gespeichert; lokale JSON-Rohdaten (`data/raw/*.json`) und `.env` bleiben über `.gitignore` geschützt.
