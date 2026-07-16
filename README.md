# Dashboard Budget Personale

**Pipeline di budgeting personale end-to-end**: dai CSV di Revolut a una dashboard HTML con forecast e sintesi narrativa generata da un LLM. Etichettatura ibrida (regole locali + API Anthropic con conferma umana), persistenza su PostgreSQL, aggregazioni in SQL, previsione in pandas.

![tests](https://github.com/giudicigabriele00-stack/dashboard_budget_mensile/actions/workflows/tests.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.12+-blue.svg)
![License](https://img.shields.io/badge/license-MIT-green.svg)

![Dashboard di esempio](docs/assets/dashboard.png)

> Dashboard generata dallo script mensile: KPI, confronto previsto-vs-effettivo, ripartizione per categoria, forecast del mese successivo e una sintesi in linguaggio naturale. I dati in immagine sono fittizi.

---

## Cosa fa

Sostituisce un foglio Google alimentato a mano. Ogni mese, in un'unica sessione da terminale:

1. **Import** — legge il CSV esportato da Revolut e ne importa solo i movimenti rilevanti (`Card Payment` / `Card Refund`, `COMPLETED`).
2. **Etichettatura ibrida** — una libreria locale di pattern `merchant → categoria` classifica la maggior parte delle transazioni; solo i merchant nuovi finiscono all'API Anthropic, che propone una categoria confermata dall'utente a terminale. La regola validata entra nella libreria, quindi il costo API tende a zero a regime.
3. **Persistenza** — le transazioni etichettate vanno su PostgreSQL (Supabase), con controllo di idempotenza: reimportare lo stesso CSV non crea duplicati.
4. **Forecast** — media ponderata sugli ultimi mesi (pandas), con importi fissi per gli abbonamenti ed esclusione delle spese one-shot che altrimenti inquinerebbero la previsione.
5. **Dashboard** — HTML statico con grafici Chart.js e una sintesi narrativa del mese generata da Claude.

```mermaid
flowchart LR
    CSV[CSV Revolut] --> P[Parser + fingerprint]
    P --> L{Pattern locale?}
    L -->|sì| DB[(PostgreSQL<br/>Supabase)]
    L -->|no| API[API Anthropic<br/>+ conferma umana]
    API --> DB
    DB -->|SQL: SUM / GROUP BY| F[Forecast pandas]
    F --> H[Dashboard HTML<br/>Chart.js + sintesi LLM]
```

## Architettura

Tre livelli con responsabilità nette:

| Livello | Tecnologia | Responsabilità |
|---|---|---|
| **Dati** | PostgreSQL su Supabase | Persistenza **e** aggregazioni: ogni `SUM`/`GROUP BY` per categoria/mese vive in SQL |
| **Logica** | Python | Parsing, etichettatura, forecast pandas, chiamate API |
| **Presentazione** | Jinja2 → HTML statico | Dashboard con grafici Chart.js |

Alcune scelte deliberate:

- **`budget/core.py` è la radice del grafo delle dipendenze**: non importa altri moduli del progetto e non tocca rete, DB o terminale. La logica difficile (fingerprint, parser, forecast, matching) resta pura e testabile senza infrastruttura.
- **Gli script in `scripts/` sono sottili**: solo orchestrazione e I/O interattivo, mai business logic. Questo rende additivo un futuro passaggio a un backend web (FastAPI): nuovi entry point sopra gli stessi moduli.
- **Il DB aggrega, Python pesa e confronta**: le aggregazioni grezze restano in SQL, pandas riceve risultati già compatti.

Per i dettagli funzionali (i quattro flussi, lo schema dati, gli invarianti, cosa è fuori scope) vedi la [**specifica funzionale**](docs/specifica-funzionale.md) e le note in [CLAUDE.md](CLAUDE.md).

## Stack

Python 3.12 · PostgreSQL (Supabase) · pandas · psycopg 3 · Pydantic · Jinja2 · Chart.js · API Anthropic (`claude-sonnet-5`)

## Come si usa

Serve un file `.env` nella root con `ANTHROPIC_API_KEY` e `SUPABASE_DIRECT_CONNECTION`.

```bash
# Setup (una tantum)
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"

# 1. Deposita il CSV Revolut in data/ e importalo
.venv/Scripts/python scripts/import_csv.py

# 2. Genera il budget previsionale del mese (revisione interattiva)
.venv/Scripts/python scripts/generate_budget.py            # mese corrente
.venv/Scripts/python scripts/generate_budget.py 2026 08    # mese specifico

# 3. Analizza il mese e produci la dashboard
.venv/Scripts/python scripts/analyze_month.py              # mese corrente
.venv/Scripts/python scripts/analyze_month.py 2026 06      # mese specifico
```

La dashboard viene scritta in `output/`. Un output di esempio con dati fittizi è in
[`docs/assets/dashboard-esempio.html`](docs/assets/dashboard-esempio.html).

## Test

```bash
.venv/Scripts/python -m pytest              # tutti i test
.venv/Scripts/python -m pytest -m "not db"  # salta i test che aprono una connessione Postgres reale
```

Il marker `db` contrassegna i test che richiedono `SUPABASE_DIRECT_CONNECTION`; girano in una transazione con rollback sul DB vero. La CI esegue `pytest -m "not db"`.

## Struttura del progetto

```
budget/            # package: un modulo per responsabilità
  core.py          #   configurazione, tassonomia, modelli, parser Revolut (puro, radice del grafo)
  db.py            #   unico modulo che tocca Postgres: schema, scritture, aggregazioni
  labeling.py      #   etichettatura ibrida (pattern locali + API)
  forecast.py      #   media ponderata in pandas
  narrative.py     #   sintesi narrativa via API
  render.py        #   rendering Jinja2 → HTML
  templates/       #   template della dashboard e del budget
scripts/           # entry point sottili da terminale (orchestrazione, I/O interattivo)
tests/             # un file di test per modulo
schema.sql         # schema PostgreSQL riallineante (niente migrazioni in v1)
docs/              # specifica funzionale, design docs, diagrammi
```

## Licenza

[MIT](LICENSE)
