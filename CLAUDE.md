# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Comandi

L'ambiente virtuale è `.venv/` e il pacchetto è installato in editable mode.

```bash
.venv/Scripts/python -m pip install -e ".[dev]"   # setup iniziale
.venv/Scripts/python -m pytest                     # tutti i test
.venv/Scripts/python -m pytest tests/test_core.py::test_fingerprint_e_deterministico -v
.venv/Scripts/python -m pytest -m "not db"         # salta i test che aprono una connessione Postgres reale
```

Il marker `db` (dichiarato in `pyproject.toml`) contrassegna i test che richiedono `SUPABASE_DIRECT_CONNECTION`. Ogni test `db` deve girare in una transazione con rollback: il DB è quello vero, non un'istanza usa e getta.

Non ci sono linter o formatter configurati.

## Contesto

Sistema personale di budget mensile: CSV Revolut → etichettatura ibrida (pattern locali + API Anthropic con conferma umana a terminale) → PostgreSQL su Supabase → forecast in pandas → dashboard HTML statica con sintesi narrativa di Claude.

Due documenti sono fonte di verità e vanno letti prima di modifiche non banali:

- `docs/specifica-funzionale.md` — specifica funzionale: i quattro flussi, lo schema dati, cosa è fuori scope in v1. (Il `README.md` è la vetrina del progetto: pitch, architettura, istruzioni d'uso.)
- `docs/design/plans/2026-07-09-dashboard-budget-personale.md` — piano di implementazione task-by-task, con i vincoli globali (§ Global Constraints) e i test da scrivere.

Il piano è stato revisionato il 2026-07-10 e riflette il layout reale: package flat `budget/` (un modulo per responsabilità: `core.py`, `db.py`, `labeling.py`, `forecast.py`, `narrative.py`, `render.py`), `schema.sql` unico riallineante al posto delle migrazioni, un file di test per modulo.

## Architettura

Tre livelli con responsabilità nette:

| Livello | Dove | Cosa fa |
|---|---|---|
| Dati | PostgreSQL/Supabase | Persistenza **e aggregazioni**: ogni `SUM`/`GROUP BY` per label/mese vive in SQL |
| Logica | Python | Parsing, etichettatura, forecast pandas, chiamate API |
| Presentazione | Jinja2 → HTML statico | Dashboard con grafici Chart.js |

La divisione SQL/Python non è arbitraria: il DB restituisce risultati già compatti, Python applica pesi e confronti. Non spostare aggregazioni in pandas.

Gli script da terminale (previsti in `scripts/`) sono **sottili**: solo orchestrazione e I/O interattivo, mai business logic. Serve a rendere il passaggio futuro a FastAPI additivo — nuovi entry point sopra gli stessi moduli.

### `budget/core.py` è la radice del grafo delle dipendenze

Non importa nessun modulo del progetto e non tocca rete, DB o terminale. Tutto punta verso `core.py` e nulla torna indietro. Contiene: `Settings`/`load_settings`, la tassonomia, i modelli di dominio (`Transazione`, `Pattern`, `RigaConfronto`), il fingerprint e il parser Revolut.

I moduli con la logica difficile (fingerprint, parser, forecast, matching) restano puri e testabili senza DB né rete. `db.py` è l'unico modulo che tocca Postgres (connessione, schema, scritture, aggregazioni); `labeling.py` e `narrative.py` gli unici che chiamano l'API.

## Invarianti da non rompere

**Tassonomia.** `core.LABELS` è la fonte di verità unica. I CHECK constraint di `schema.sql` la replicano su tre tabelle e `tests/test_db.py` verifica che restino allineati. Aggiungere una label = modificare `LABELS` **e** ogni lista in `schema.sql`, poi riapplicare lo schema: è riallineante (i CHECK vengono droppati e ricreati a ogni esecuzione, senza toccare le righe), non esistono migrazioni. `SUBSCRIPTION_LABELS`, `ONE_SHOT_SUBCATEGORIES`, `MANUAL_ONLY_LABELS` sono sottoinsiemi di `LABELS` e ognuno pilota una regola del forecast (importi fissi / esclusi dalla media / proposti a 0 e inseriti a mano).

**Idempotenza.** Il CSV Revolut non espone un ID: `row_fingerprint` hasha i campi identificanti dopo normalizzazione canonica (`quantize` sull'importo, `strip().upper()` sulle stringhe — senza, `-12.5` e `-12.50` produrrebbero hash diversi e il duplicato passerebbe). `assign_ids` aggiunge un contatore di occorrenza *scopato per fingerprint*: poiché il fingerprint contiene già il timestamp al secondo, il conteggio è di fatto per-istante e non per-file, quindi export con finestre temporali diverse assegnano gli stessi ID alle stesse righe. A DB, `ON CONFLICT (id_transazione) DO NOTHING`.

**Parser.** Si importano solo `Type ∈ {"Card Payment", "Card Refund"}` e `State = COMPLETED`. Un `Type` sconosciuto **solleva**: sparire in silenzio da un totale mensile è peggio che fermare l'import. Le righe `PENDING` si scartano perché importo e timestamp cambiano al completamento, invalidando l'ID. I `Card Refund` si importano con importo positivo.

**Segno degli importi.** `importo` conserva il segno del CSV (negativo = spesa). Ogni aggregazione di spesa usa `SUM(-importo)`.

**Denaro.** `decimal.Decimal` in Python, `NUMERIC(10,2)` in Postgres. Mai `float`.

## Chiamate all'API Anthropic

- Modello: `claude-sonnet-5`, senza date-suffix. L'ID vive nell'unica costante `core.MODELLO`; i system prompt sono costanti di modulo (`SYSTEM`). I test verificano la costante, non il literal.
- Niente `temperature`, `top_p`, `top_k`.
- Niente prefill assistant (restituisce 400): per output strutturato usare `client.messages.parse()` con un modello Pydantic.
- Niente `cache_control`: i system prompt del progetto (~300 token) sono sotto la soglia minima cacheabile.

## Segreti

`.env` in root (gitignorato) con `ANTHROPIC_API_KEY` e `SUPABASE_DIRECT_CONNECTION`. `load_settings()` lo cerca in `BUDGET_ROOT` (default: root del repo), non risalendo dalla cwd, e non sovrascrive variabili già presenti nell'ambiente — è ciò che rende la funzione testabile con `monkeypatch.setenv`.

## Convenzioni

Codice, commenti, docstring, nomi dei test e messaggi di commit sono **in italiano**. I commenti spiegano *perché* una scelta è deliberata (perché si scartano i PENDING, perché il fingerprint normalizza), non cosa fa la riga sotto.
