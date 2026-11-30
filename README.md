# botdetec

Modularer Bot-Detektor für **YouTube** und **X** mit lokaler NLP-/Graph-Analyse (`sentence-transformers`, `scikit-learn`, `NetworkX`) und **Neon PostgreSQL** als Datenbank-Backend.

## Architektur & Projektstruktur

```text
botdetec/
├── collectors/
│   ├── __init__.py
│   ├── youtube_collector.py   # YouTube Data API v3 (Kommentare, Replies, Kanal-Batches)
│   └── x_collector.py         # X API v2 (Tweepy) + realistischer Sample-Fallback
├── analyzers/
│   ├── __init__.py
│   ├── nlp_features.py        # Lokale MiniLM-Embeddings, Hashtag-Hijacking, DBSCAN-Cluster
│   ├── behavior_features.py   # Account-Alter, Handles, Ratios, URLs, Homoglyphen, Bursts
│   ├── scorer.py              # Gewichteter Bot-Score (0–100), FP-Schutz & Bot-Typisierung
│   └── network_profiler.py    # NetworkX-Kampagnenerkennung & Patient-Zero-Bestimmung
├── database/
│   ├── __init__.py
│   ├── schema.sql             # Finales Neon-Schema (accounts, posts, campaigns, watchlist)
│   └── db_client.py           # Neon-Client mit Batch-Upserts & Watchlist-CRUD
├── data/
│   └── raw/                   # Lokaler Ordner für Rohdaten-Exporte (gitignored)
├── scripts/
│   ├── inspect_data.py        # Rich-Inspektion für youtube_*.json & x_*.json
│   └── test_db.py             # End-to-End-Verifikation des Neon-Schemas
├── app.py                     # Interaktives Streamlit-Dashboard (inkl. Ziele & Watchlist)
├── main.py                    # Zentraler CLI-Einstiegspunkt
├── requirements.txt           # Python-Abhängigkeiten
└── .env.example               # Vorlage für Umgebungsvariablen
```

## CLI-Befehle & Dashboard

```bash
# Einzelnes YouTube-Video abrufen + inspizieren
python3 main.py fetch-youtube --video-id <VIDEO_ID> --max 50

# Neueste Videos eines YouTube-Kanals (@Handle, Kanal-URL oder UC...) abrufen & analysieren
python3 main.py fetch-youtube --channel "@Kanalname" --videos 3 --max 100

# X-Hashtag-Daten abrufen (oder Sample-Fallback ohne X_BEARER_TOKEN) + inspizieren
python3 main.py fetch-x --hashtag <HASHTAG> --max 50

# Komplette Analyse-Pipeline ausführen & Ergebnisse in Neon speichern
python3 main.py analyze --input data/raw/

# Alle aktiven Watchlist-Ziele aus Neon automatisch scannen
python3 main.py scan-watchlist

# Analysedaten in Neon & data/raw/ bereinigen (Watchlist bleibt erhalten; optional --include-watchlist)
python3 main.py clear-db --yes

# Interaktives Streamlit-Dashboard starten
streamlit run app.py
```

## Konfiguration

Benötigte Umgebungsvariablen in `.env` (siehe `.env.example`):

- `DATABASE_URL` – Neon-PostgreSQL-Verbindungsstring
- `YOUTUBE_API_KEY` – YouTube Data API v3 Key
- `X_BEARER_TOKEN` – X API v2 Bearer Token (optional; automatischer Fallback bei leerem Token)
