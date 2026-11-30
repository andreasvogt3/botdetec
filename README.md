# botdetec

Modularer Bot-Detektor für **YouTube** und **X** mit **Neon PostgreSQL** als Datenbank-Backend.

## Architektur & Projektstruktur

```text
botdetec/
├── collectors/
│   ├── __init__.py
│   ├── youtube_collector.py   # YouTube-Kommentare & Kanal-Metadaten
│   └── x_collector.py         # X-Hashtags & User-Metadaten
├── analyzers/
│   ├── __init__.py
│   ├── nlp_features.py        # Text- & Hashtag-Analyse
│   ├── behavior_features.py   # Zeit- & Account-Metriken
│   └── scorer.py              # Bot-Score & Bot-Typisierung
├── database/
│   ├── __init__.py
│   ├── schema.sql             # PostgreSQL-Schema (bot_records, bot_events)
│   └── db_client.py           # Neon-PostgreSQL-Client inkl. Batch-Inserts
├── data/
│   └── raw/                   # Lokaler Ordner für Rohdaten-Exporte (gitignored)
├── scripts/
│   ├── inspect_data.py        # Inspektion lokaler Rohdaten-Exporte
│   └── test_db.py             # End-to-End-Verifikation der Neon-DB-Verbindung
├── main.py                    # Zentraler CLI-Einstiegspunkt
├── requirements.txt           # Python-Abhängigkeiten
└── .env.example               # Vorlage für Umgebungsvariablen
```

## Konfiguration

Benötigte Umgebungsvariablen in `.env` (siehe `.env.example`):

- `DATABASE_URL` – Neon-PostgreSQL-Verbindungsstring
- `YOUTUBE_API_KEY` – YouTube Data API v3 Key
- `X_BEARER_TOKEN` – X API Bearer Token

## Status

Aktuell liegt das modulare Grundgerüst mit einsatzbereiter Neon-Datenbankanbindung (`database/`) sowie Platzhalter-Schnittstellen (`NotImplementedError`) für Datensammlung, Feature-Extraktion, Scoring und CLI-Steuerung vor.
