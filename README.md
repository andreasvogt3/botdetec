<p align="center">
  <img src="assets/logo_banner.png" alt="Bot Detector — DETECT • ANALYZE • OSINT" width="720" />
</p>

<h1 align="center">Bot Detector — DETECT • ANALYZE • OSINT (<code>botdetec</code>)</h1>

<p align="center">
  Modulare OSINT- &amp; Threat-Intelligence-Plattform zur Erkennung koordinierter Bots, Spam-Netzwerke und Kampagnen auf <strong>YouTube</strong>, <strong>X (Twitter)</strong> und <strong>Reddit</strong> — mit lokaler KI/NLP-Analyse, interaktiver Weltkarte, plattformübergreifendem Benchmarking und <strong>Neon PostgreSQL</strong>.
</p>

---

## Inhaltsverzeichnis

1. [Funktionen im Überblick](#funktionen-im-überblick)
2. [Architektur & Projektstruktur](#architektur--projektstruktur)
3. [Schnellstart & Installation](#schnellstart--installation)
4. [Konfiguration (.env)](#konfiguration-env)
5. [Dashboard-Anleitung (5 Arbeitsbereiche)](#dashboard-anleitung-5-arbeitsbereiche)
6. [CLI-Referenz (Kommandozeile)](#cli-referenz-kommandozeile)
7. [Methodik: Bot-Score-Vergabe, False-Positive- & Duplikat-Schutz](#methodik-bot-score-vergabe-false-positive---duplikat-schutz)

---

## Funktionen im Überblick

- **Plattform-Datenerfassung (YouTube, X & Reddit):**
  - **YouTube Data API v3:** Automatische Auflösung von Kanal-Handles (`@Kanalname`), Kanal-URLs, Channel-IDs (`UC...`) und Video-/Shorts-URLs inkl. **Shorts-Filter (> 3 Min.)**, Videolänge, Kommentaranzahl, Top-Level-Kommentaren, Antworten (Replies) sowie 50er-Batch-Kanal-Metadaten (inkl. `country`).
  - **Reddit via Arctic Shift (Live-API, kostenlos ohne Key) + optional PRAW OAuth2:** Scannt Subreddits (`r/<Subreddit>`) oder einzelne Threads (`<POST_ID>` / Thread-URL) inkl. Kommentar-Antwortbäumen, historischem Karma, Account-Alter, Default-Avatar-Status, Sleeper-Account-Erkennung und Auto-Handle-Prüfung.
  - **X API v2 (Tweepy), Playwright-Session-Collector + Sample-Fallback:** Ruft aktuelle Hashtag-Tweets inkl. Profil-Metadaten und Standort (`location`) ab. Ohne `X_BEARER_TOKEN` und ohne lokale Playwright-Session greift automatisch ein realistischer Demo-Fallback im identischen Schema (inkl. normaler Nutzer, Ironie/Gegenrede als False-Positive-Test und koordinierter Spam-Bots).
- **Lokale NLP-, Verhaltens- & Netzwerkanalyse (keine Vektoren in der DB):**
  - Lokale Satz-Embeddings (`paraphrase-multilingual-MiniLM-L12-v2`) für **Hashtag-Hijacking-Erkennung** und **DBSCAN-Spintax-Clustering** (Embeddings bleiben im RAM und werden nicht in Neon gespeichert).
  - Verhaltens- & Profilsignale: Account-Alter, numerische & auto-generierte Handles, Follower/Following-Ratio, Reddit-Karma-/Sleeper-Anomalien, Default-Avatar, Phishing-/Krypto-URLs, Unicode-Homoglyphen (ohne Emoji-Fehlalarme), zeitliche Sync-Bursts (`<= 60s`) sowie YouTube- & Reddit-Scam-Antwortketten.
  - **NetworkX-Kampagnenerkennung** inkl. automatischer Bestimmung von **Patient Zero** (frühester Account im Netzwerk).
- **Interaktives Threat-Intelligence-Dashboard (Streamlit + Plotly):**
  - **Weltkarte der Herkunftsländer** (YouTube-Kanal-Länder & X-Profil-Standorte; Reddit stellt kein öffentliches Länderfeld bereit) mit Regionen-Fokus, Risikometriken und CSV-Export.
  - **Benchmark & Direktvergleich** auf drei Ebenen: *Kanäle, Subreddits & Hashtags*, *Videos & Reddit-Posts* sowie *Plattformen* (`YouTube`, `X`, `Reddit`).
  - **Explainable-AI-Dossier** pro Account (aufgeschlüsselte Signalgewichte, plattformspezifische KPIs inkl. Reddit-Karma, 24h-Aktivitätsprofil, zugehörige Posts & Direktlinks) und **Evidence Cards** für verdächtige Kommentare.
  - **Persistente Watchlist** und geschützte **Datenbank-Reset-Werkzeuge** in Neon PostgreSQL.

---

## Architektur & Projektstruktur

```text
botdetec/
├── assets/
│   ├── logo.png                # Freigestelltes Rund-Emblem (Dashboard, 512x512)
│   ├── favicon.png             # Browser-Tab-Favicon (128x128)
│   └── logo_banner.png         # Hero-Banner "DETECT • ANALYZE • OSINT" (16:9, README)
├── collectors/
│   ├── youtube_collector.py    # YouTube Data API v3, Kanal-/Video-Resolver & Shorts-Filter
│   ├── x_collector.py          # X-Quellenkette: API v2 -> Playwright -> Sample-Fallback
│   ├── x_scraper.py            # Playwright-Collector (SearchTimeline-GraphQL, x-login)
│   ├── x_source.py             # Leichtgewichtige X-Quellenerkennung (für Dashboard-Status)
│   ├── reddit_collector.py     # Reddit via Arctic Shift Live-API, PRAW OAuth2 & Sample-Fallback
│   └── reddit_source.py        # Leichtgewichtige Reddit-Quellenerkennung & Ziel-Parser
├── analyzers/
│   ├── nlp_features.py         # Lokale MiniLM-Embeddings, Hashtag-Hijacking, DBSCAN-Cluster
│   ├── behavior_features.py    # Account-Alter, Handles, Karma, URLs, Homoglyphen, Bursts, Reply-Chains
│   ├── scorer.py               # Gewichteter Bot-Score (0–100), FP-Schutz & 5 Bot-Typen
│   └── network_profiler.py     # NetworkX-Kampagnenerkennung & Patient-Zero-Bestimmung
├── database/
│   ├── schema.sql              # Neon-PostgreSQL-Schema (accounts, posts, campaigns, watchlist)
│   └── db_client.py            # Pooled Neon-Client, Batch-Upserts, Watchlist-CRUD & Clear/Delete
├── ui/
│   ├── theme.py                # OSINT Dark-Slate Design-System, CSS, Plotly-Theme & HTML-Cards
│   ├── geo.py                  # ISO-Ländercodes, Standort-Normalisierung & Plotly-Weltkarte
│   └── comparison.py           # Benchmark-Engine für Kanäle, Subreddits, Hashtags, Videos & Posts
├── scripts/
│   ├── inspect_data.py         # UTF-8-sichere Rich-Inspektion für youtube_*, x_* & reddit_*.json
│   └── test_db.py              # End-to-End-Verifikation des Neon-Schemas
├── tests/
│   ├── test_comparison.py      # Unit-Tests für plattformübergreifende Vergleichsebenen
│   ├── test_reddit_collector.py # Unit-Tests für Reddit/Arctic-Shift-Parser & Pipeline
│   └── test_x_scraper.py       # Unit-Tests für SearchTimeline-GraphQL-Parser & Pipeline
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

> **Hinweis zur Startzeit:** Das Dashboard importiert beim Start bewusst **kein** PyTorch, keine NLP-Modelle, kein Playwright und kein PRAW. Es liest direkt und gecacht aus Neon PostgreSQL. Live-Scans aus der Oberfläche starten die Analyse-Pipeline in einem isolierten UTF-8-Subprozess.

---

## Konfiguration (`.env`)

Kopiere `.env.example` nach `.env` (`.env` wird niemals nach Git committed):

| Variable | Pflicht | Beschreibung |
| :--- | :---: | :--- |
| `DATABASE_URL` | Ja | Pooled Neon PostgreSQL Connection String (`postgresql://...?sslmode=require`) |
| `YOUTUBE_API_KEY` | Für YouTube | YouTube Data API v3 Schlüssel aus der Google Cloud Console |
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

## Dashboard-Anleitung (5 Arbeitsbereiche)

In der linken **Sidebar** findest du die Navigation, eine eingeklappte Live-Übersicht deiner **Watchlist** sowie **globale Filter** (Plattform, YouTube-Kanal, Video / Post / Hashtag, Mindest-Bot-Score, Bot-Typ) inkl. *Filter zurücksetzen*.

### 1. Lagebild & Weltkarte
- **Executive KPIs:** Analysierte Accounts, Hochverdächtige (`>= 70`), erkannte Kampagnen und Ø Bot-Score.
- **Weltkarte (Herkunftsländer):** Interaktive Choropleth-Karte auf Basis öffentlicher YouTube-Kanal-Länder und X-Profil-Standorte (Reddit stellt kein öffentliches Länderfeld bereit) — umschaltbar nach Account-Fokus (`Auffällig & Bots >= 40`, `Hochverdächtig >= 70`, `Alle Accounts >= 0`), Farb-Metrik (`Accounts`, `Verdächtig >= 40`, `Ø Bot-Score`, `Bot-Anteil %`) und Region (`Weltweit`, `Europa`, `Nordamerika`, `Asien`) inkl. Top-Länder-Ranking und **CSV-Export**.
- **Risiko- & Typ-Verteilung** (mit Option zum Ausblenden von Score 0 und logarithmischer Y-Achse) sowie **Top-5 Handlungsbedarf** mit 1-Klick-Sprung ins Account-Dossier.

### 2. Vergleich (Benchmark)
- Wähle die **Vergleichsebene**:
  - `Kanäle, Subreddits & Hashtags` (YouTube-Kanäle vs. Reddit-Subreddits vs. X-Hashtags)
  - `Videos & Reddit-Posts` (einzelne YouTube-Videos vs. einzelne Reddit-Threads)
  - `Plattformen` (`YouTube` vs. `X (Twitter)` vs. `Reddit`)
- Vergleiche beliebig viele Ziele direkt nebeneinander anhand einer **Vergleichsmatrix** (inkl. CSV-Export) und vier synchronisierten Charts:
  - **Ø Bot-Score & Bot-Rate (%)** im Gruppenvergleich
  - **Bot-Typ-Zusammensetzung (100%-Balken)**
  - **Bot-Score-Verteilung (Box-Plot)**
  - **Top-Herkunftsländer (Heatmap)** oder **normiertes 24h-Aktivitätsprofil (UTC)**

### 3. Ermittlung (Accounts, Dossier & Kommentare)
- **Verdächtige Accounts & Dossier:** Kompakt-Tabelle mit Bot-Score-Fortschrittsbalken, Herkunftsland, Gruppierung (Bot-Typ, Quelle / Ziel, Land, Plattform) und CSV-/JSON-Export. Ein Klick auf eine Tabellenzeile lädt direkt darunter das **Explainable-AI-Dossier** (alle ausgelösten Signale mit deutschen Klartext-Labels + Gewichtungen, plattformspezifische KPIs inkl. Reddit-Karma, festes 24h-Profil `00–23 UTC` mit Burst-Badge, Direktlink zum Profil und alle Posts des Accounts).
- **Verdächtige Kommentare & Posts:** Darstellung als **Evidence Cards** oder kompakte Tabelle mit Volltextsuche, Direktlink zum Original-Kommentar/Post, Signal-Chips und CSV-Export.

### 4. Kampagnen & Netzwerk
- Interaktiver **NetworkX-/Plotly-Graph** koordinierter Bot-Cluster mit Kanten-Filter (`Alle`, `Text-Cluster`, `Sync-Burst`, `YouTube-Antwortkette` bzw. `Reddit-Antwortkette`).
- Der früheste Account wird als **★ Patient Zero** hervorgehoben und lässt sich direkt im Dossier öffnen.

### 5. Scans, Watchlist & Datenbank-Reset
- **YouTube-Kanal & Video-Auswahl:** Kanal-Handle (`@Kanalname`), Kanal-URL, Channel-ID oder Video-URL prüfen, **Shorts (> 3 Min.) optional ausblenden**, gewünschte Videos per Checkbox wählen und mit einem Klick abrufen & analysieren.
- **X-Hashtag-Auswahl:** Kommagetrennte Hashtags (`#<Hashtag1>, #<Hashtag2>`) sofort analysieren oder speichern, inkl. Status-Hinweis (`X API`, `Playwright-Session aktiv` oder `Demo-Fallback`).
- **Reddit-Subreddit & Thread:** Subreddits (`r/<Subreddit>`) oder einzelne Thread-URLs scannen, inkl. Status-Hinweis (`Arctic Shift (Live-API)`, `Reddit API (OAuth2)` oder `Demo-Fallback`).
- **Gespeicherte Watchlist:** Aktiv/Pausiert-Schalter, gezielter Einzel-Scan (`▶`), Löschen oder **alle aktiven Ziele mit einem Klick scannen**.
- **Danger Zone (eingeklappt):** Nach Aktivieren der Bestätigungs-Checkbox kannst du alle Analysedaten leeren (Watchlist bleibt erhalten), einen kompletten Reset inkl. Watchlist durchführen oder gezielt ein einzelnes Ziel (Video, Post, Subreddit oder Hashtag) entfernen.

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

# 4. Reddit-Subreddit oder einzelnen Thread abrufen (Arctic Shift Live-API ohne Key, optional OAuth2 oder --sample)
python3 main.py fetch-reddit --subreddit "r/<SUBREDDIT>" --posts 3 --max 50
python3 main.py fetch-reddit --post "https://www.reddit.com/r/<SUBREDDIT>/comments/<POST_ID>/" --max 100

# 5. Lokale Rohdateien aus data/raw/ analysieren & in Neon PostgreSQL speichern
python3 main.py analyze --input data/raw/
python3 main.py analyze --input data/raw/youtube_<VIDEO_ID>.json

# 6. Alle aktiven Watchlist-Ziele aus Neon automatisch durchlaufen
python3 main.py scan-watchlist
python3 main.py scan-watchlist --platform reddit

# 7. Datenbank bereinigen (Watchlist bleibt standardmäßig erhalten)
python3 main.py clear-db --yes
python3 main.py clear-db --yes --include-watchlist
python3 main.py clear-db --yes --target "video:<VIDEO_ID>"
```

---

## Methodik: Bot-Score-Vergabe, False-Positive- & Duplikat-Schutz

Jeder Account erhält einen kalibrierten **Bot-Score zwischen `0` und `100`**, der im Dashboard (Arbeitsbereich *Ermittlung → Explainable-AI-Dossier*) für jeden einzelnen Account transparent aufgeschlüsselt wird.

### 1. Ablauf der Score-Berechnung (4 Stufen)

1. **Indikator-Prüfung & Roh-Score:** Alle ausgelösten Profil-, Inhalts-, NLP- und Koordinations-Signale (siehe Tabellen unten) werden zu einem Roh-Score aufsummiert (`raw_score = Summe der Gewichte`). Jedes Signal ist dabei klar als **Stark** oder **Schwach** klassifiziert.
2. **Dämpfung etablierter, organischer Accounts (`× 0,35`):** Hat ein Account höchstens **1 starkes Signal** und **keinerlei Hochrisiko-Merkmale** (keine verdächtige URL/Scam-CTA, kein numerisches Bot-Handle, kein auffälliges Follower-Verhältnis, kein Sync-Burst, Hashtag-Hijacking `< 0,45`), wird der Roh-Score mit **`0,35`** multipliziert, sobald eine der beiden Bedingungen zutrifft:
   - Account-Alter `>= 365` Tage ohne Default-Avatar, **oder**
   - etablierter Reddit-Account (Subreddit-Moderator **oder** `>= 180` Tage alt mit `>= 500` Comment-Karma).
3. **Strenger Multi-Signal-False-Positive-Deckel:** Kein einzelnes isoliertes Merkmal (z. B. ein neuer Account, Ironie, scharfe Gegenrede oder fehlende YouTube-Uploads) kann allein einen hohen Bot-Score auslösen. Der finale Score wird anhand der Anzahl **starker** Signale gedeckelt (`final_score = min(raw_score, Deckel)`, begrenzt auf `0–100`):

| Anzahl starker Signale | Maximal möglicher Bot-Score | Wirkung |
| :---: | :---: | :--- |
| **0** | **20** | Bleibt immer im unauffälligen Bereich (`< 40`) |
| **1** | **35** | Bleibt unterhalb der Verdachtsschwelle (`< 40`) |
| **2** | **64** | Maximal mittleres Risiko (`40–69`), niemals Hochrisiko (`>= 70`) |
| **>= 3** | **100** | Voller Risiko-Bereich ab `70` freigeschaltet |

4. **Risikostufen im Dashboard:**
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
| `text_cluster_coordination` | **+18** | Stark | Mindestens 2 verschiedene Accounts posten semantisch nahezu identische / Spintax-Texte (DBSCAN auf MiniLM-Embeddings mit Kosinus-Distanz `eps = 0,22`, `min_samples = 2`) |
| `scam_reply_chain` | **+16** | Stark | Teilnahme an einer YouTube- oder Reddit-Antwortkette, in der verdächtige URLs, Scam-CTAs oder Unicode-Obfuskation auftreten |
| `unicode_obfuscation` | **+15** | Stark | Unsichtbare Zero-Width-Zeichen innerhalb von Wörtern, `>= 3` mathematische Zierzeichen (Fancy-Font) oder gemischte Schriftsysteme (z. B. Latein + Kyrillisch) im selben Wort — **ausdrücklich ohne** Fehlalarme bei Emojis (ZWJ) oder rein kyrillischen Texten |
| `numeric_handle` | **+14** | Stark | Typisches Bot-Präfix mit Ziffern (`user_`, `crypto_`, `wallet_`, `trader_`, …), `>= 5` angehängte Ziffern, `>= 4` angehängte Ziffern bei `>= 30 %` Ziffernanteil oder `>= 6` Ziffern bei `>= 45 %` Ziffernanteil |
| `temporal_sync_burst` | **+14** | Stark | Zeitlich synchrones Posten innerhalb von `<= 60` Sekunden mit `>= 2` anderen Accounts im selben Text-Cluster, mit `>= 2` gemeinsamen Hashtags, beidseitigen Scam-URLs/CTAs oder im selben Antwort-Thread |
| `young_account` | **+10** | Stark | Account-Alter `14` bis `< 30` Tage *(greift nur, wenn `very_young_account` nicht aktiv ist)* |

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

### 3. Zuordnung der 5 Bot-Typen

Ein Account wird erst als Bot-Typ klassifiziert, wenn **`Bot-Score >= 45`** **und** mindestens **`2` starke Signale** vorliegen (andernfalls immer **`Unauffällig`**). Die Zuweisung erfolgt in fester Prioritätsreihenfolge:

1. **`Krypto/Phishing-Spam`** — Scam-CTA erkannt **oder** verdächtige URL in Kombination mit Hashtag-Hijacking (`>= 0,45`) bzw. einer Scam-Antwortkette.
2. **`Klick-Bait/Malware`** — Verdächtige URL, Unicode-Obfuskation oder Teilnahme an einer Scam-Antwortkette.
3. **`Koordinierte Kampagne / Astroturfing`** — Mitglied eines Multi-Account-Text-Clusters (mit oder ohne zeitlichen Sync-Burst).
4. **`Engagement-Farming`** — Auffälliges Follower/Following-Verhältnis oder zeitlicher Sync-Burst.
5. **`Unauffällig`** — Alle übrigen Accounts unterhalb der Schwelle.

---

### 4. Rechenbeispiele

- **Regulärer Zuschauer (YouTube):** 3 Jahre alter Account, eigenes Profilbild, 0 eigene Videos, sachlicher Kommentar → `+4` (`yt_zero_videos_only`, Schwach), `0` starke Signale → organische Dämpfung `4 × 0,35` = **`1,4` (`Unauffällig`)**.
- **Neuer, aber harmloser Nutzer (Reddit):** 5 Tage altes Konto (`+18`), auto-generiertes Handle (`+10`), Standard-Avatar (`+8`), aber normales Karma und normaler Kommentar → `1` starkes Signal, Roh-Score `36` → Multi-Signal-Deckel greift bei `35` → **`35,0` (`Unauffällig`)**.
- **Koordinierter Spam-Bot:** 2 Tage alt (`+18`), numerisches Handle (`+14`), Scam-URL (`+22`), DBSCAN-Text-Cluster (`+18`), Sync-Burst (`+14`) → `5` starke Signale, kein Deckel, Roh-Score `86` → **`86,0` (`Krypto/Phishing-Spam`)**.

---

### 5. Duplikat-Schutz & Datensparsamkeit

- **Automatischer Duplikat-Schutz in Neon:**
  - `accounts` und `posts` nutzen `PRIMARY KEY` + `UNIQUE (platform, platform_*_id)` mit atomarem `ON CONFLICT DO UPDATE` (Upsert).
  - `campaigns` werden pro analysiertem `target_context` transaktional ersetzt.
  - `watchlist` normalisiert YouTube-URLs/Handles, X-Hashtags und Reddit-Subreddits/-Threads case-insensitiv, sodass dasselbe Ziel niemals doppelt angelegt wird.
- **Datensparsamkeit:** Roh-Embeddings werden ausschließlich im lokalen Arbeitsspeicher berechnet und nie in Neon gespeichert; lokale JSON-Rohdaten (`data/raw/*.json`), `.env` und `data/x_session.json` bleiben über `.gitignore` geschützt.
