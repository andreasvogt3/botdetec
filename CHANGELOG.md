# Changelog

Alle nennenswerten Änderungen an **Bot Detector (`botdetec`)** werden in dieser Datei dokumentiert.

Das Format orientiert sich an [Keep a Changelog](https://keepachangelog.com/de/1.1.0/).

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

[v0.0.2-alpha]: https://github.com/andreasvogt3/botdetec/releases/tag/v0.0.2-alpha
[v0.0.1-alpha]: https://github.com/andreasvogt3/botdetec/tree/release/v.0.0.1-alpha
