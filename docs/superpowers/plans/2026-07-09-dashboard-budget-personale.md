# Dashboard Budget Personale — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Costruire il sistema descritto in `README.md`: import CSV Revolut → etichettatura ibrida (pattern locali + API Anthropic con conferma umana) → PostgreSQL su Supabase → forecast in pandas → dashboard HTML con grafici e sintesi narrativa di Claude.

**Architecture:** Tre livelli con responsabilità nette. PostgreSQL (Supabase) persiste e aggrega: tutte le somme per label/mese sono `GROUP BY` in SQL. Python orchestra: parsing CSV, etichettatura, forecast con pandas, chiamate API. Jinja2 rende HTML statico con grafici Chart.js. Ogni flusso è uno script da terminale in `scripts/`, sottile: contiene solo orchestrazione e I/O interattivo, mai business logic (quella vive in `src/budget/` ed è testata senza terminale).

**Tech Stack:** Python 3.12 · psycopg 3 (connessione Postgres diretta) · pandas · anthropic SDK · Jinja2 · Chart.js via CDN · pytest.

## Global Constraints

- **Modello Claude:** `claude-sonnet-5` in ogni chiamata API. Mai date-suffix sull'ID.
- **Sampling params rimossi:** `temperature`, `top_p`, `top_k` temperatura 0.00.
- **Prefill assistant rimosso:** l'ultimo turno `role: "assistant"` restituisce 400. Per output strutturato usare `client.messages.parse()` con un modello Pydantic.
- **Prompt caching:** NON aggiungere `cache_control` a nessuna chiamata. Il prefisso minimo cacheabile su Opus 4.8 è 4096 token; i nostri system prompt (tassonomia, ~300 token) sono sotto soglia e non caccerebbero comunque — aggiungere il marker pagherebbe solo il premio di scrittura.
- **Chiave di idempotenza:** SHA-256 di `Started Date` (con ora) + importo + descrizione + prodotto + valuta, più un contatore di occorrenza. Colonna `id_transazione`, non `id_revolut` — il CSV Revolut non espone un ID.
- **Filtro parser:** importare solo righe con `Type = CARD_PAYMENT` **e** `State = COMPLETED`. Tutto il resto viene scartato.
- **Segno degli importi:** `importo` è salvato con il segno del CSV (negativo = spesa, positivo = rimborso). Ogni aggregazione di spesa usa `SUM(-importo)`.
- **Tassonomia:** `src/budget/taxonomy.py` è la fonte di verità unica. I CHECK constraint SQL la replicano; il test `tests/test_schema_taxonomy.py` verifica che restino allineati.
- **Segreti:** solo da `.env`, mai hardcoded, mai committati. `.env` esiste già con `ANTHROPIC_API_KEY`, `SUPABASE_DIRECT_CONNECTION`, `SUPABASE_SECRET_KEY`.
- **Decimali:** importi come `decimal.Decimal` in Python e `NUMERIC(10,2)` in Postgres. Mai `float` su denaro.
- **Palette grafici:** categorical slot 1 = `#2a78d6` (blu, "previsto"), slot 2 = `#1baf7a` (aqua, "effettivo"). Aqua è sotto 3:1 di contrasto su superficie chiara: si applica la *relief rule*, quindi la dashboard include sempre anche la tabella dei valori.

---

## File Structure

```
dashboard_budget_mensile/
├── .env                          # esiste già, mai committato
├── .gitignore                    # Task 0
├── pyproject.toml                # Task 0
├── README.md                     # esiste già
├── data/
│   ├── inbox/                    # CSV Revolut depositati qui dall'utente
│   └── processed/                # CSV già importati, spostati qui
├── output/                       # HTML generati
├── sql/
│   ├── 001_transazioni.sql       # Task 4
│   ├── 002_budget.sql            # Task 4
│   └── 003_merchant_pattern.sql  # Task 6
├── src/budget/
│   ├── __init__.py
│   ├── config.py                 # Task 0 — carica e valida .env
│   ├── taxonomy.py               # Task 1 — fonte di verità delle label
│   ├── fingerprint.py            # Task 2 — chiave di idempotenza
│   ├── parsers/
│   │   ├── __init__.py
│   │   ├── base.py               # Task 3 — dataclass Transazione
│   │   └── revolut.py            # Task 3 — parser CSV Revolut
│   ├── db.py                     # Task 4 — connessione psycopg
│   ├── migrate.py                # Task 4 — runner migrazioni SQL
│   ├── repository.py             # Task 5 — insert/select tipizzati
│   ├── labeling/
│   │   ├── __init__.py
│   │   ├── patterns.py           # Task 6 — matching merchant→label
│   │   ├── claude.py             # Task 7 — proposta via API Anthropic
│   │   └── interactive.py        # Task 8 — human-in-the-loop a terminale
│   ├── queries.py                # Task 10 — aggregazioni SQL
│   ├── forecast.py               # Task 11 — media ponderata pandas
│   ├── narrative.py              # Task 13 — sintesi narrativa Claude
│   ├── render.py                 # Task 12 — Jinja2 → HTML
│   └── templates/
│       ├── dashboard.html.j2     # Task 12
│       └── budget.html.j2        # Task 15
├── scripts/
│   ├── import_csv.py             # Task 9  — Flusso 1
│   ├── analyze_month.py          # Task 14 — Flussi 2 e 4
│   └── generate_budget.py        # Task 15 — Flusso 3
└── tests/
    ├── conftest.py               # Task 4 — fixture DB con rollback
    ├── test_config.py            # Task 0
    ├── test_taxonomy.py          # Task 1
    ├── test_fingerprint.py       # Task 2
    ├── test_revolut_parser.py    # Task 3
    ├── test_schema_taxonomy.py   # Task 4
    ├── test_repository.py        # Task 5
    ├── test_patterns.py          # Task 6
    ├── test_claude_labeling.py   # Task 7
    ├── test_interactive.py       # Task 8
    ├── test_queries.py           # Task 10
    ├── test_forecast.py          # Task 11
    ├── test_render.py            # Task 12
    └── test_narrative.py         # Task 13
```

**Perché questa divisione.** I moduli che contengono la logica difficile — fingerprint, parser, forecast, matching — non toccano né il DB né la rete, quindi sono testabili con test veloci e deterministici. `repository.py` è l'unico punto che scrive su Postgres; `labeling/claude.py` e `narrative.py` sono gli unici che chiamano l'API. Gli script in `scripts/` non contengono logica: se domani arriva FastAPI (§10 del README), si scrivono nuovi entry point sopra gli stessi moduli senza toccarli.

---

### Task 0: Bootstrap del progetto

**Files:**
- Create: `.gitignore`, `pyproject.toml`, `src/budget/__init__.py`, `src/budget/config.py`
- Create: `tests/test_config.py`
- Create (vuote, con `.gitkeep`): `data/inbox/`, `data/processed/`, `output/`

**Interfaces:**
- Produces: `budget.config.Settings` (frozen dataclass) con i campi `anthropic_api_key: str`, `supabase_dsn: str`, `inbox_dir: Path`, `processed_dir: Path`, `output_dir: Path`, `sql_dir: Path`; e `budget.config.load_settings() -> Settings`.

- [ ] **Step 1: Inizializza il repository git**

Il progetto non è ancora un repo git. Serve prima di ogni commit.

```bash
cd /c/Users/giudi/progetti/tool/dashboard_budget_mensile
git init
git checkout -b feat/budget-v1
```

- [ ] **Step 2: Scrivi `.gitignore`**

Il `.env` contiene chiavi API vere. Deve essere ignorato prima del primo `git add`.

```gitignore
.env
.venv/
__pycache__/
*.pyc
.pytest_cache/
data/inbox/*
data/processed/*
!data/**/.gitkeep
output/*
!output/.gitkeep
```

- [ ] **Step 3: Scrivi `pyproject.toml`**

```toml
[project]
name = "budget"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "psycopg[binary]>=3.2",
    "pandas>=2.2",
    "anthropic>=0.69",
    "python-dotenv>=1.0",
    "jinja2>=3.1",
    "pydantic>=2.9",
]
[project.optional-dependencies]
dev = ["pytest>=8.0"]

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
testpaths = ["tests"]
markers = ["db: test che richiede una connessione Postgres reale"]
```

- [ ] **Step 4: Crea l'ambiente virtuale e installa**

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
```

Atteso: `Successfully installed budget-0.1.0 ...`

- [ ] **Step 5: Scrivi il test che fallisce**

`tests/test_config.py`:

```python
import pytest

from budget.config import load_settings


def test_load_settings_legge_le_variabili(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("SUPABASE_DIRECT_CONNECTION", "postgresql://u:p@h:5432/db")
    monkeypatch.setenv("BUDGET_ROOT", str(tmp_path))

    settings = load_settings()

    assert settings.anthropic_api_key == "sk-ant-test"
    assert settings.supabase_dsn == "postgresql://u:p@h:5432/db"
    assert settings.inbox_dir == tmp_path / "data" / "inbox"
    assert settings.inbox_dir.is_dir()


def test_load_settings_senza_api_key_solleva(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("SUPABASE_DIRECT_CONNECTION", "postgresql://u:p@h:5432/db")
    monkeypatch.setenv("BUDGET_ROOT", str(tmp_path))

    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        load_settings()
```

- [ ] **Step 6: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_config.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.config'`.

- [ ] **Step 7: Implementa `src/budget/config.py`**

`load_dotenv()` non sovrascrive variabili già presenti nell'ambiente: è quello che rende testabile la funzione con `monkeypatch.setenv`.

```python
"""Caricamento e validazione della configurazione da .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str
    supabase_dsn: str
    inbox_dir: Path
    processed_dir: Path
    output_dir: Path
    sql_dir: Path


def _require(nome: str) -> str:
    valore = os.environ.get(nome, "").strip()
    if not valore:
        raise RuntimeError(f"Variabile d'ambiente mancante o vuota: {nome}")
    return valore


def load_settings() -> Settings:
    load_dotenv(override=False)

    root = Path(os.environ.get("BUDGET_ROOT", Path(__file__).resolve().parents[2]))
    inbox = root / "data" / "inbox"
    processed = root / "data" / "processed"
    output = root / "output"
    for directory in (inbox, processed, output):
        directory.mkdir(parents=True, exist_ok=True)

    return Settings(
        anthropic_api_key=_require("ANTHROPIC_API_KEY"),
        supabase_dsn=_require("SUPABASE_DIRECT_CONNECTION"),
        inbox_dir=inbox,
        processed_dir=processed,
        output_dir=output,
        sql_dir=root / "sql",
    )
```

Crea anche `src/budget/__init__.py` vuoto.

- [ ] **Step 8: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_config.py -v
```

Atteso: `2 passed`.

- [ ] **Step 9: Verifica che `.env` non sia tracciato**

Questo è il controllo che impedisce di committare la chiave API. Non saltarlo.

```bash
git add -A
git status --short
```

Atteso: `.env` **non** deve comparire nell'output. Se compare, correggi `.gitignore` prima di committare.

- [ ] **Step 10: Commit**

```bash
git commit -m "feat: bootstrap progetto e caricamento configurazione"
```

---

### Task 1: Tassonomia canonica

**Files:**
- Create: `src/budget/taxonomy.py`
- Test: `tests/test_taxonomy.py`

**Interfaces:**
- Produces: `LABELS: dict[str, tuple[str, ...]]`, `SUBSCRIPTION_LABELS: frozenset[str]`, `ONE_SHOT_SUBCATEGORIES: frozenset[str]`, `MANUAL_ONLY_LABELS: frozenset[str]`, `all_labels() -> tuple[str, ...]`, `all_sottocategorie() -> tuple[str, ...]`, `is_valid(label: str, sottocategoria: str | None) -> bool`.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_taxonomy.py`:

```python
from budget import taxonomy


def test_lifestyle_ha_le_sue_sottocategorie():
    assert taxonomy.LABELS["lifestyle"] == ("cene", "colazioni", "vacanze", "eventi")


def test_label_senza_figli_accetta_solo_none():
    assert taxonomy.is_valid("shopping", None) is True
    assert taxonomy.is_valid("shopping", "cene") is False


def test_label_con_figli_richiede_una_sottocategoria_valida():
    assert taxonomy.is_valid("lifestyle", "cene") is True
    assert taxonomy.is_valid("lifestyle", "palestra") is False
    assert taxonomy.is_valid("lifestyle", None) is False


def test_label_inventata_non_e_valida():
    assert taxonomy.is_valid("criptovalute", None) is False


def test_one_shot_sono_sottoinsieme_delle_sottocategorie():
    assert taxonomy.ONE_SHOT_SUBCATEGORIES <= set(taxonomy.all_sottocategorie())


def test_subscription_sono_sottoinsieme_delle_label():
    assert taxonomy.SUBSCRIPTION_LABELS <= set(taxonomy.all_labels())


def test_manual_only_sono_sottoinsieme_delle_label():
    assert taxonomy.MANUAL_ONLY_LABELS <= set(taxonomy.all_labels())
```

- [ ] **Step 2: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_taxonomy.py -v
```

Atteso: FAIL con `ImportError: cannot import name 'taxonomy'`.

- [ ] **Step 3: Implementa `src/budget/taxonomy.py`**

```python
"""Fonte di verità unica della tassonomia delle label.

Ogni altro punto del sistema (CHECK constraint SQL, prompt per Claude,
esclusioni del forecast) deriva da qui. Aggiungere una label significa
modificare LABELS e aggiungere una migrazione SQL che aggiorni i CHECK;
il test tests/test_schema_taxonomy.py verifica che i due restino allineati.
"""

from __future__ import annotations

# label di primo livello -> sottocategorie ammesse (tupla vuota = nessun figlio)
LABELS: dict[str, tuple[str, ...]] = {
    "subscription svago": (),
    "subscription info/lavoro": (),
    "shopping": (),
    "libri/studio": (),
    "lifestyle": ("cene", "colazioni", "vacanze", "eventi"),
    "sport/health": ("palestra", "sport", "esami", "integratori", "dentista"),
    "tasse": (),
}

# Importi fissi: il forecast le riporta invariate dall'ultimo mese, senza media.
SUBSCRIPTION_LABELS: frozenset[str] = frozenset(
    {"subscription svago", "subscription info/lavoro"}
)

# Spese per natura non ricorrenti: escluse dal calcolo della media ponderata,
# altrimenti una vacanza da 1.200 EUR a luglio gonfia la previsione di agosto.
ONE_SHOT_SUBCATEGORIES: frozenset[str] = frozenset(
    {"vacanze", "eventi", "esami", "dentista"}
)

# Label che il codice non puo' prevedere: il forecast le propone a 0 e l'utente
# le inserisce a mano nel passo interattivo (es. tasse note in anticipo).
MANUAL_ONLY_LABELS: frozenset[str] = frozenset({"tasse"})


def all_labels() -> tuple[str, ...]:
    return tuple(LABELS)


def all_sottocategorie() -> tuple[str, ...]:
    return tuple(sub for figli in LABELS.values() for sub in figli)


def is_valid(label: str, sottocategoria: str | None) -> bool:
    figli = LABELS.get(label)
    if figli is None:
        return False
    if not figli:
        return sottocategoria is None
    return sottocategoria in figli
```

- [ ] **Step 4: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_taxonomy.py -v
```

Atteso: `7 passed`.

- [ ] **Step 5: Commit**

```bash
git add src/budget/taxonomy.py tests/test_taxonomy.py
git commit -m "feat: tassonomia canonica delle label"
```

---

### Task 2: Chiave di idempotenza

**Files:**
- Create: `src/budget/fingerprint.py`
- Test: `tests/test_fingerprint.py`

**Interfaces:**
- Produces: `row_fingerprint(data_esecuzione: datetime, importo: Decimal, impresa: str, conto: str, valuta: str) -> str` e `assign_ids(fingerprints: Sequence[str]) -> list[str]`.

**Perché due funzioni.** `row_fingerprint` normalizza e hasha i campi di una riga. Due caffè identici lo stesso secondo produrrebbero lo stesso fingerprint: `assign_ids` aggiunge un contatore di occorrenza *scopato per fingerprint*. Poiché il fingerprint contiene già il timestamp, il conteggio è di fatto per-istante, non per-file — quindi due export con finestre temporali diverse assegnano gli stessi ID alle stesse righe.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_fingerprint.py`:

```python
from datetime import datetime
from decimal import Decimal

from budget.fingerprint import assign_ids, row_fingerprint


def _fp(**overrides):
    campi = dict(
        data_esecuzione=datetime(2026, 7, 9, 8, 15, 32),
        importo=Decimal("-12.50"),
        impresa="PAYPAL *NETFLIX",
        conto="Current",
        valuta="EUR",
    )
    campi.update(overrides)
    return row_fingerprint(**campi)


def test_fingerprint_e_deterministico():
    assert _fp() == _fp()


def test_normalizza_maiuscole_e_spazi():
    assert _fp() == _fp(impresa="  paypal *netflix  ")


def test_normalizza_i_decimali():
    assert _fp() == _fp(importo=Decimal("-12.5"))


def test_importi_diversi_danno_fingerprint_diversi():
    assert _fp() != _fp(importo=Decimal("-12.51"))


def test_secondi_diversi_danno_fingerprint_diversi():
    assert _fp() != _fp(data_esecuzione=datetime(2026, 7, 9, 8, 15, 33))


def test_assign_ids_distingue_righe_identiche():
    fps = ["aaa", "aaa", "bbb"]
    ids = assign_ids(fps)
    assert len(set(ids)) == 3


def test_assign_ids_e_stabile_tra_import_successivi():
    primo = assign_ids(["aaa", "bbb", "aaa"])
    secondo = assign_ids(["aaa", "bbb", "aaa"])
    assert primo == secondo


def test_assign_ids_ignora_le_righe_extra_di_un_export_piu_ampio():
    # Un export piu' ampio contiene le stesse due occorrenze di "aaa" piu'
    # altre righe: gli ID assegnati ad "aaa" devono restare identici.
    stretto = assign_ids(["aaa", "aaa"])
    ampio = assign_ids(["zzz", "aaa", "yyy", "aaa", "www"])
    assert [i for i in ampio if i in stretto] == stretto
```

- [ ] **Step 2: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_fingerprint.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.fingerprint'`.

- [ ] **Step 3: Implementa `src/budget/fingerprint.py`**

```python
"""Chiave di idempotenza per le transazioni.

Il CSV Revolut non espone un ID transazione, quindi lo costruiamo:
hash deterministico dei campi identificanti, piu' un contatore di occorrenza
che distingue due addebiti realmente identici (stesso merchant, stesso importo,
stesso secondo). Il contatore e' una rete di sicurezza: con Started Date al
secondo la collisione e' praticamente impossibile, ma il suo fallimento
significherebbe scartare in silenzio una spesa reale.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal


def _sha256(testo: str) -> str:
    return hashlib.sha256(testo.encode("utf-8")).hexdigest()


def row_fingerprint(
    data_esecuzione: datetime,
    importo: Decimal,
    impresa: str,
    conto: str,
    valuta: str,
) -> str:
    """Hash dei campi identificanti, dopo normalizzazione canonica.

    La normalizzazione non e' cosmetica: se un export scrive -12.5 e il
    successivo -12.50, senza quantize otterremmo due hash diversi per la
    stessa transazione e il duplicato passerebbe.
    """
    parti = [
        data_esecuzione.isoformat(timespec="seconds"),
        f"{importo.quantize(Decimal('0.01'))}",
        impresa.strip().upper(),
        conto.strip().upper(),
        valuta.strip().upper(),
    ]
    return _sha256("|".join(parti))


def assign_ids(fingerprints: Sequence[str]) -> list[str]:
    """Trasforma i fingerprint in ID univoci aggiungendo l'indice di occorrenza."""
    occorrenze: Counter[str] = Counter()
    ids: list[str] = []
    for fp in fingerprints:
        seq = occorrenze[fp]
        occorrenze[fp] += 1
        ids.append(_sha256(f"{fp}|{seq}"))
    return ids
```

- [ ] **Step 4: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_fingerprint.py -v
```

Atteso: `8 passed`.

- [ ] **Step 5: Commit**

```bash
git add src/budget/fingerprint.py tests/test_fingerprint.py
git commit -m "feat: chiave di idempotenza con hash e contatore di occorrenza"
```

---

### Task 3: Parser CSV Revolut

**Files:**
- Create: `src/budget/parsers/__init__.py`, `src/budget/parsers/base.py`, `src/budget/parsers/revolut.py`
- Test: `tests/test_revolut_parser.py`

**Interfaces:**
- Consumes: `budget.fingerprint.row_fingerprint`, `budget.fingerprint.assign_ids` (Task 2).
- Produces: `budget.parsers.base.Transazione` (frozen dataclass: `id_transazione: str`, `conto_di_esecuzione: str`, `data_esecuzione: datetime`, `importo: Decimal`, `impresa: str`, `valuta: str`, `label: str | None = None`, `sottocategoria: str | None = None`) e `budget.parsers.revolut.parse_revolut_csv(path: Path) -> list[Transazione]`.

Le colonne del CSV Revolut sono: `Type, Product, Started Date, Completed Date, Description, Amount, Fee, Currency, State, Balance`. Mappatura: `Started Date → data_esecuzione`, `Product → conto_di_esecuzione`, `Description → impresa`, `Amount → importo`, `Currency → valuta`.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_revolut_parser.py`:

```python
from datetime import datetime
from decimal import Decimal

from budget.parsers.revolut import parse_revolut_csv

CSV = """Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance
CARD_PAYMENT,Current,2026-07-09 08:15:32,2026-07-10 03:00:00,PAYPAL *NETFLIX,-12.50,0.00,EUR,COMPLETED,100.00
CARD_PAYMENT,Current,2026-07-09 08:15:32,2026-07-10 03:00:00,PAYPAL *NETFLIX,-12.50,0.00,EUR,COMPLETED,87.50
TOPUP,Current,2026-07-08 10:00:00,2026-07-08 10:00:00,Bonifico da conto,500.00,0.00,EUR,COMPLETED,600.00
CARD_PAYMENT,Current,2026-07-07 12:00:00,,Bar Rossi,-1.20,0.00,EUR,PENDING,99.00
CARD_PAYMENT,Current,2026-07-06 09:00:00,2026-07-07 03:00:00,ZALANDO SE,25.00,0.00,EUR,COMPLETED,120.00
"""


def _scrivi(tmp_path, contenuto=CSV):
    percorso = tmp_path / "account-statement.csv"
    percorso.write_text(contenuto, encoding="utf-8")
    return percorso


def test_importa_solo_card_payment_completed(tmp_path):
    transazioni = parse_revolut_csv(_scrivi(tmp_path))
    # scartate: TOPUP (non e' una spesa) e PENDING (importo ancora mutabile)
    assert len(transazioni) == 3
    assert all(t.conto_di_esecuzione == "Current" for t in transazioni)


def test_usa_started_date_non_completed_date(tmp_path):
    transazioni = parse_revolut_csv(_scrivi(tmp_path))
    assert transazioni[0].data_esecuzione == datetime(2026, 7, 9, 8, 15, 32)


def test_importo_e_decimal_col_segno_del_csv(tmp_path):
    transazioni = parse_revolut_csv(_scrivi(tmp_path))
    assert transazioni[0].importo == Decimal("-12.50")


def test_i_rimborsi_positivi_sono_importati(tmp_path):
    transazioni = parse_revolut_csv(_scrivi(tmp_path))
    rimborso = next(t for t in transazioni if t.impresa == "ZALANDO SE")
    assert rimborso.importo == Decimal("25.00")


def test_due_righe_identiche_hanno_id_diversi(tmp_path):
    transazioni = parse_revolut_csv(_scrivi(tmp_path))
    netflix = [t for t in transazioni if "NETFLIX" in t.impresa]
    assert len(netflix) == 2
    assert netflix[0].id_transazione != netflix[1].id_transazione


def test_reimportare_lo_stesso_csv_produce_gli_stessi_id(tmp_path):
    primo = parse_revolut_csv(_scrivi(tmp_path))
    secondo = parse_revolut_csv(_scrivi(tmp_path))
    assert [t.id_transazione for t in primo] == [t.id_transazione for t in secondo]


def test_le_transazioni_nascono_senza_label(tmp_path):
    transazioni = parse_revolut_csv(_scrivi(tmp_path))
    assert all(t.label is None and t.sottocategoria is None for t in transazioni)
```

- [ ] **Step 2: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_revolut_parser.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.parsers'`.

- [ ] **Step 3: Implementa `src/budget/parsers/base.py`**

```python
"""Modello normalizzato di una transazione, indipendente dalla fonte.

Aggiungere una seconda fonte (Amex, conto bancario) significa scrivere un
nuovo parser che produce Transazione, non rifattorizzare quello esistente.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class Transazione:
    id_transazione: str
    conto_di_esecuzione: str
    data_esecuzione: datetime
    importo: Decimal
    impresa: str
    valuta: str
    label: str | None = None
    sottocategoria: str | None = None

    def etichettata(self, label: str, sottocategoria: str | None) -> "Transazione":
        return replace(self, label=label, sottocategoria=sottocategoria)
```

Crea anche `src/budget/parsers/__init__.py` vuoto.

- [ ] **Step 4: Implementa `src/budget/parsers/revolut.py`**

```python
"""Parser del CSV esportato da Revolut.

Due regole di filtro, entrambe deliberate:

- Type == CARD_PAYMENT: la carta e' usata come ricaricabile, quindi TOPUP,
  TRANSFER, EXCHANGE e ATM sono movimenti tra tasche dell'utente, non spese.
- State == COMPLETED: una riga PENDING puo' cambiare importo o timestamp
  quando si completa (ricattura al ristorante, cambio valuta). Importarla
  significherebbe creare un ID che poi non corrisponde piu' alla riga finale.

I rimborsi arrivano come CARD_PAYMENT con importo positivo e vengono importati:
un reso Zalando deve abbassare il totale della label shopping.
"""

from __future__ import annotations

import csv
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from budget.fingerprint import assign_ids, row_fingerprint
from budget.parsers.base import Transazione

_TIPO_AMMESSO = "CARD_PAYMENT"
_STATO_AMMESSO = "COMPLETED"
_FORMATO_DATA = "%Y-%m-%d %H:%M:%S"


def parse_revolut_csv(path: Path) -> list[Transazione]:
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        righe = [
            r
            for r in csv.DictReader(handle)
            if r["Type"].strip() == _TIPO_AMMESSO
            and r["State"].strip() == _STATO_AMMESSO
        ]

    grezze = [
        {
            "conto_di_esecuzione": r["Product"].strip(),
            "data_esecuzione": datetime.strptime(
                r["Started Date"].strip(), _FORMATO_DATA
            ),
            "importo": Decimal(r["Amount"].strip()),
            "impresa": r["Description"].strip(),
            "valuta": r["Currency"].strip(),
        }
        for r in righe
    ]

    fingerprints = [
        row_fingerprint(
            data_esecuzione=g["data_esecuzione"],
            importo=g["importo"],
            impresa=g["impresa"],
            conto=g["conto_di_esecuzione"],
            valuta=g["valuta"],
        )
        for g in grezze
    ]

    return [
        Transazione(id_transazione=id_tx, **grezza)
        for id_tx, grezza in zip(assign_ids(fingerprints), grezze, strict=True)
    ]
```

- [ ] **Step 5: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_revolut_parser.py -v
```

Atteso: `7 passed`.

- [ ] **Step 6: Verifica il parser contro un CSV reale**

Il test usa un CSV sintetico. Prima di andare avanti, esegui il parser su un export vero depositato in `data/inbox/` e controlla che il conteggio abbia senso.

```bash
.venv/Scripts/python -c "
from pathlib import Path
from budget.parsers.revolut import parse_revolut_csv
import csv, collections
p = next(Path('data/inbox').glob('*.csv'))
with p.open(newline='', encoding='utf-8-sig') as f:
    tipi = collections.Counter(r['Type'] for r in csv.DictReader(f))
print('Type presenti nel file:', dict(tipi))
print('Transazioni importate:', len(parse_revolut_csv(p)))
"
```

Se compaiono `Type` inattesi, fermati e chiedi all'utente se vanno importati prima di proseguire: scoprirlo a valle significherebbe ricaricare mesi di dati.

- [ ] **Step 7: Commit**

```bash
git add src/budget/parsers tests/test_revolut_parser.py
git commit -m "feat: parser CSV Revolut con filtro CARD_PAYMENT/COMPLETED"
```

---

### Task 4: Schema DB e runner di migrazioni

**Files:**
- Create: `src/budget/db.py`, `src/budget/migrate.py`
- Create: `sql/001_transazioni.sql`, `sql/002_budget.sql`
- Create: `tests/conftest.py`, `tests/test_schema_taxonomy.py`

**Interfaces:**
- Consumes: `budget.config.load_settings` (Task 0), `budget.taxonomy` (Task 1).
- Produces: `budget.db.connect(dsn: str) -> psycopg.Connection`, `budget.migrate.run_migrations(conn, sql_dir: Path) -> list[str]` (ritorna le versioni applicate in questa esecuzione).

- [ ] **Step 1: Scrivi le migrazioni SQL**

`sql/001_transazioni.sql` — i valori nei CHECK replicano `taxonomy.LABELS`. Il test dello Step 5 verifica che restino allineati.

```sql
CREATE TABLE IF NOT EXISTS transazioni (
    id_transazione      TEXT PRIMARY KEY,
    conto_di_esecuzione TEXT          NOT NULL,
    data_esecuzione     TIMESTAMP     NOT NULL,
    importo             NUMERIC(10,2) NOT NULL,
    impresa             TEXT          NOT NULL,
    valuta              TEXT          NOT NULL,
    label               TEXT          NOT NULL,
    sottocategoria      TEXT,
    CONSTRAINT label_valida CHECK (label IN (
        'subscription svago',
        'subscription info/lavoro',
        'shopping',
        'libri/studio',
        'lifestyle',
        'sport/health',
        'tasse'
    )),
    CONSTRAINT sottocategoria_valida CHECK (sottocategoria IS NULL OR sottocategoria IN (
        'cene', 'colazioni', 'vacanze', 'eventi',
        'palestra', 'sport', 'esami', 'integratori', 'dentista'
    ))
);

CREATE INDEX IF NOT EXISTS idx_transazioni_data
    ON transazioni (data_esecuzione);
```

`sql/002_budget.sql`:

```sql
CREATE TABLE IF NOT EXISTS budget (
    anno    SMALLINT      NOT NULL,
    mese    SMALLINT      NOT NULL CHECK (mese BETWEEN 1 AND 12),
    label   TEXT          NOT NULL,
    importo NUMERIC(10,2) NOT NULL,
    PRIMARY KEY (anno, mese, label),
    CONSTRAINT budget_label_valida CHECK (label IN (
        'subscription svago',
        'subscription info/lavoro',
        'shopping',
        'libri/studio',
        'lifestyle',
        'sport/health',
        'tasse'
    ))
);
```

- [ ] **Step 2: Implementa `src/budget/db.py` e `src/budget/migrate.py`**

`src/budget/db.py`:

```python
"""Connessione Postgres diretta a Supabase.

Connessione diretta (non client REST) perche' tutte le aggregazioni del
Flusso 2 devono restare eseguite lato DB, in SQL vero.
"""

from __future__ import annotations

import psycopg
from psycopg.rows import dict_row


def connect(dsn: str) -> psycopg.Connection:
    return psycopg.connect(dsn, row_factory=dict_row)
```

`src/budget/migrate.py`:

```python
"""Runner di migrazioni: applica in ordine i file .sql non ancora eseguiti."""

from __future__ import annotations

from pathlib import Path

import psycopg

_TABELLA = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    versione     TEXT PRIMARY KEY,
    applicata_il TIMESTAMP NOT NULL DEFAULT now()
)
"""


def run_migrations(conn: psycopg.Connection, sql_dir: Path) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(_TABELLA)
        cur.execute("SELECT versione FROM schema_migrations")
        applicate = {r["versione"] for r in cur.fetchall()}

        nuove: list[str] = []
        for percorso in sorted(Path(sql_dir).glob("*.sql")):
            versione = percorso.stem
            if versione in applicate:
                continue
            cur.execute(percorso.read_text(encoding="utf-8"))
            cur.execute(
                "INSERT INTO schema_migrations (versione) VALUES (%s)", (versione,)
            )
            nuove.append(versione)
    conn.commit()
    return nuove
```

- [ ] **Step 3: Scrivi `tests/conftest.py`**

La fixture apre una transazione e fa rollback: i test toccano il DB reale ma non lasciano righe. I test marcati `db` si saltano se `SUPABASE_DIRECT_CONNECTION` non è nell'ambiente.

```python
import os

import pytest

from budget.db import connect
from budget.migrate import run_migrations
from budget.config import load_settings


@pytest.fixture(scope="session")
def _dsn():
    dsn = os.environ.get("SUPABASE_DIRECT_CONNECTION")
    if not dsn:
        from dotenv import load_dotenv

        load_dotenv(override=False)
        dsn = os.environ.get("SUPABASE_DIRECT_CONNECTION")
    if not dsn:
        pytest.skip("SUPABASE_DIRECT_CONNECTION non configurata")
    return dsn


@pytest.fixture(scope="session")
def _schema_pronto(_dsn):
    settings = load_settings()
    with connect(_dsn) as conn:
        run_migrations(conn, settings.sql_dir)
    return True


@pytest.fixture
def conn(_dsn, _schema_pronto):
    """Connessione con rollback automatico: nessun test lascia righe a DB."""
    connessione = connect(_dsn)
    try:
        yield connessione
    finally:
        connessione.rollback()
        connessione.close()
```

- [ ] **Step 4: Applica le migrazioni**

```bash
.venv/Scripts/python -c "
from budget.config import load_settings
from budget.db import connect
from budget.migrate import run_migrations
s = load_settings()
with connect(s.supabase_dsn) as c:
    print('applicate:', run_migrations(c, s.sql_dir))
"
```

Atteso: `applicate: ['001_transazioni', '002_budget']`. Rieseguendo: `applicate: []`.

- [ ] **Step 5: Scrivi il test di allineamento tassonomia ↔ CHECK**

`tests/test_schema_taxonomy.py`. Questo test è il meccanismo che rende vero il «punto unico» del README: se aggiungi una label a `taxonomy.py` senza una migrazione SQL, fallisce.

```python
from datetime import datetime
from decimal import Decimal

import psycopg
import pytest

from budget import taxonomy

pytestmark = pytest.mark.db


def _inserisci(conn, label, sottocategoria, id_tx="test-1"):
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO transazioni (id_transazione, conto_di_esecuzione,
                data_esecuzione, importo, impresa, valuta, label, sottocategoria)
            VALUES (%s, 'Current', %s, %s, 'TEST', 'EUR', %s, %s)
            """,
            (id_tx, datetime(2026, 1, 1), Decimal("-1.00"), label, sottocategoria),
        )


def test_ogni_label_della_tassonomia_e_accettata_dal_db(conn):
    for i, label in enumerate(taxonomy.all_labels()):
        sub = taxonomy.LABELS[label][0] if taxonomy.LABELS[label] else None
        _inserisci(conn, label, sub, id_tx=f"label-{i}")


def test_ogni_sottocategoria_della_tassonomia_e_accettata_dal_db(conn):
    for i, sub in enumerate(taxonomy.all_sottocategorie()):
        label = next(l for l, figli in taxonomy.LABELS.items() if sub in figli)
        _inserisci(conn, label, sub, id_tx=f"sub-{i}")


def test_il_db_rifiuta_una_label_inventata(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        _inserisci(conn, "criptovalute", None)


def test_il_db_rifiuta_una_sottocategoria_inventata(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        _inserisci(conn, "lifestyle", "aperitivi")
```

- [ ] **Step 6: Esegui i test e verifica che passino**

```bash
.venv/Scripts/python -m pytest tests/test_schema_taxonomy.py -v
```

Atteso: `4 passed`.

- [ ] **Step 7: Commit**

```bash
git add src/budget/db.py src/budget/migrate.py sql/ tests/conftest.py tests/test_schema_taxonomy.py
git commit -m "feat: schema Postgres, runner migrazioni e test di allineamento tassonomia"
```

---

### Task 5: Repository — insert idempotente

**Files:**
- Create: `src/budget/repository.py`
- Test: `tests/test_repository.py`

**Interfaces:**
- Consumes: `budget.parsers.base.Transazione` (Task 3), `budget.taxonomy.is_valid` (Task 1).
- Produces: `insert_transazioni(conn, transazioni: Sequence[Transazione]) -> int` (ritorna il numero di righe *effettivamente inserite*, scartando i duplicati) e `save_budget(conn, anno: int, mese: int, voci: Mapping[str, Decimal]) -> None`.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_repository.py`:

```python
from datetime import datetime
from decimal import Decimal

import pytest

from budget.parsers.base import Transazione
from budget.repository import insert_transazioni, save_budget

pytestmark = pytest.mark.db


def _tx(id_tx="abc", label="shopping", sottocategoria=None):
    return Transazione(
        id_transazione=id_tx,
        conto_di_esecuzione="Current",
        data_esecuzione=datetime(2026, 7, 9, 8, 15, 32),
        importo=Decimal("-12.50"),
        impresa="ZALANDO SE",
        valuta="EUR",
        label=label,
        sottocategoria=sottocategoria,
    )


def test_inserisce_le_transazioni(conn):
    assert insert_transazioni(conn, [_tx("a"), _tx("b")]) == 2


def test_reinserire_le_stesse_righe_non_crea_duplicati(conn):
    insert_transazioni(conn, [_tx("a")])
    assert insert_transazioni(conn, [_tx("a")]) == 0
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) AS n FROM transazioni WHERE id_transazione = 'a'")
        assert cur.fetchone()["n"] == 1


def test_rifiuta_una_transazione_senza_label(conn):
    with pytest.raises(ValueError, match="senza label"):
        insert_transazioni(conn, [_tx("a", label=None)])


def test_rifiuta_una_coppia_label_sottocategoria_incoerente(conn):
    with pytest.raises(ValueError, match="non valida"):
        insert_transazioni(conn, [_tx("a", label="shopping", sottocategoria="cene")])


def test_save_budget_sovrascrive_il_mese(conn):
    save_budget(conn, 2026, 7, {"shopping": Decimal("100.00")})
    save_budget(conn, 2026, 7, {"shopping": Decimal("150.00")})
    with conn.cursor() as cur:
        cur.execute(
            "SELECT importo FROM budget WHERE anno=2026 AND mese=7 AND label='shopping'"
        )
        assert cur.fetchone()["importo"] == Decimal("150.00")
```

- [ ] **Step 2: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_repository.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.repository'`.

- [ ] **Step 3: Implementa `src/budget/repository.py`**

`ON CONFLICT DO NOTHING` è ciò che rende vero il criterio di successo #2 del README: l'idempotenza diventa una proprietà garantita dal DB, non una speranza.

```python
"""Unico punto del sistema che scrive su Postgres."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal

import psycopg

from budget import taxonomy
from budget.parsers.base import Transazione


def insert_transazioni(
    conn: psycopg.Connection, transazioni: Sequence[Transazione]
) -> int:
    for t in transazioni:
        if t.label is None:
            raise ValueError(f"Transazione {t.id_transazione} senza label")
        if not taxonomy.is_valid(t.label, t.sottocategoria):
            raise ValueError(
                f"Coppia non valida per {t.id_transazione}: "
                f"({t.label!r}, {t.sottocategoria!r})"
            )

    if not transazioni:
        return 0

    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO transazioni (id_transazione, conto_di_esecuzione,
                data_esecuzione, importo, impresa, valuta, label, sottocategoria)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id_transazione) DO NOTHING
            """,
            [
                (
                    t.id_transazione,
                    t.conto_di_esecuzione,
                    t.data_esecuzione,
                    t.importo,
                    t.impresa,
                    t.valuta,
                    t.label,
                    t.sottocategoria,
                )
                for t in transazioni
            ],
        )
        inserite = cur.rowcount
    return inserite


def save_budget(
    conn: psycopg.Connection, anno: int, mese: int, voci: Mapping[str, Decimal]
) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO budget (anno, mese, label, importo)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (anno, mese, label) DO UPDATE SET importo = EXCLUDED.importo
            """,
            [(anno, mese, label, importo) for label, importo in voci.items()],
        )
```

- [ ] **Step 4: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_repository.py -v
```

Atteso: `5 passed`.

Se `test_reinserire_le_stesse_righe_non_crea_duplicati` fallisce perché `cur.rowcount` vale `-1`, verifica di essere su psycopg ≥ 3.2: è da quella versione che `executemany` popola `rowcount` con la somma delle righe effettivamente affette, che è esattamente ciò su cui si regge il conteggio dei duplicati.

- [ ] **Step 5: Commit**

```bash
git add src/budget/repository.py tests/test_repository.py
git commit -m "feat: repository con insert idempotente e salvataggio budget"
```

---

### Task 6: Libreria di pattern merchant→label

**Files:**
- Create: `src/budget/labeling/__init__.py`, `src/budget/labeling/patterns.py`
- Create: `sql/003_merchant_pattern.sql`
- Test: `tests/test_patterns.py`

**Interfaces:**
- Consumes: `budget.taxonomy.is_valid` (Task 1).
- Produces: `budget.labeling.patterns.Pattern` (frozen dataclass: `pattern: str`, `label: str`, `sottocategoria: str | None`), `match_pattern(impresa: str, patterns: Sequence[Pattern]) -> Pattern | None`, `load_patterns(conn) -> list[Pattern]`, `save_pattern(conn, pattern: Pattern) -> None`.

**Perché la libreria vive a DB e non in un JSON.** È dato mutabile scritto dal flusso interattivo. In un JSON tracciato da git, ogni import sporcherebbe il working tree. Il DB è già la sede della persistenza e lo script ha già la connessione aperta.

- [ ] **Step 1: Scrivi la migrazione `sql/003_merchant_pattern.sql`**

```sql
CREATE TABLE IF NOT EXISTS merchant_pattern (
    pattern        TEXT PRIMARY KEY,
    label          TEXT NOT NULL,
    sottocategoria TEXT,
    creato_il      TIMESTAMP NOT NULL DEFAULT now(),
    CONSTRAINT pattern_label_valida CHECK (label IN (
        'subscription svago',
        'subscription info/lavoro',
        'shopping',
        'libri/studio',
        'lifestyle',
        'sport/health',
        'tasse'
    ))
);
```

- [ ] **Step 2: Scrivi il test che fallisce**

`tests/test_patterns.py`:

```python
import pytest

from budget.labeling.patterns import (
    Pattern,
    load_patterns,
    match_pattern,
    save_pattern,
)

NETFLIX = Pattern("netflix", "subscription svago", None)
ZALANDO = Pattern("zalando", "shopping", None)


def test_match_per_sottostringa_non_per_uguaglianza():
    assert match_pattern("PAYPAL *NETFLIX", [NETFLIX]) == NETFLIX
    assert match_pattern("NETFLIX.COM AMSTERDAM", [NETFLIX]) == NETFLIX


def test_match_e_case_insensitive():
    assert match_pattern("netflix.com", [NETFLIX]) == NETFLIX


def test_merchant_sconosciuto_non_matcha():
    assert match_pattern("BAR ROSSI", [NETFLIX, ZALANDO]) is None


def test_vince_il_pattern_piu_lungo():
    generico = Pattern("bar", "lifestyle", "colazioni")
    specifico = Pattern("bar rossi", "lifestyle", "cene")
    assert match_pattern("BAR ROSSI MILANO", [generico, specifico]) == specifico


def test_pattern_con_coppia_invalida_e_rifiutato():
    with pytest.raises(ValueError, match="non valida"):
        Pattern("x", "shopping", "cene").valida()


@pytest.mark.db
def test_save_e_load_fanno_roundtrip(conn):
    save_pattern(conn, NETFLIX)
    assert NETFLIX in load_patterns(conn)


@pytest.mark.db
def test_salvare_due_volte_lo_stesso_pattern_aggiorna(conn):
    save_pattern(conn, Pattern("netflix", "subscription svago", None))
    save_pattern(conn, Pattern("netflix", "subscription info/lavoro", None))
    trovati = [p for p in load_patterns(conn) if p.pattern == "netflix"]
    assert trovati == [Pattern("netflix", "subscription info/lavoro", None)]
```

- [ ] **Step 3: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_patterns.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.labeling'`.

- [ ] **Step 4: Implementa `src/budget/labeling/patterns.py`**

Il matching è per sottostringa perché i merchant nei CSV arrivano sporchi (`PAYPAL *NETFLIX`, `NETFLIX.COM AMSTERDAM`). Vince il pattern più lungo così che una regola specifica possa sovrascriverne una generica.

```python
"""Libreria locale di pattern merchant -> label.

Primo filtro dell'etichettatura ibrida: solo i merchant che nessun pattern
riconosce finiscono all'API Anthropic. A regime la libreria intercetta la
quasi totalita' delle transazioni, quindi il costo API tende a zero.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import psycopg

from budget import taxonomy


@dataclass(frozen=True)
class Pattern:
    pattern: str
    label: str
    sottocategoria: str | None

    def valida(self) -> "Pattern":
        if not taxonomy.is_valid(self.label, self.sottocategoria):
            raise ValueError(
                f"Coppia non valida: ({self.label!r}, {self.sottocategoria!r})"
            )
        return self


def match_pattern(impresa: str, patterns: Sequence[Pattern]) -> Pattern | None:
    ago = impresa.lower()
    candidati = [p for p in patterns if p.pattern.lower() in ago]
    if not candidati:
        return None
    return max(candidati, key=lambda p: len(p.pattern))


def load_patterns(conn: psycopg.Connection) -> list[Pattern]:
    with conn.cursor() as cur:
        cur.execute("SELECT pattern, label, sottocategoria FROM merchant_pattern")
        return [Pattern(**riga) for riga in cur.fetchall()]


def save_pattern(conn: psycopg.Connection, pattern: Pattern) -> None:
    pattern.valida()
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO merchant_pattern (pattern, label, sottocategoria)
            VALUES (%s, %s, %s)
            ON CONFLICT (pattern) DO UPDATE
                SET label = EXCLUDED.label, sottocategoria = EXCLUDED.sottocategoria
            """,
            (pattern.pattern.lower(), pattern.label, pattern.sottocategoria),
        )
```

Crea anche `src/budget/labeling/__init__.py` vuoto.

- [ ] **Step 5: Applica la migrazione ed esegui i test**

```bash
.venv/Scripts/python -c "
from budget.config import load_settings
from budget.db import connect
from budget.migrate import run_migrations
s = load_settings()
with connect(s.supabase_dsn) as c: print('applicate:', run_migrations(c, s.sql_dir))
"
.venv/Scripts/python -m pytest tests/test_patterns.py -v
```

Atteso: `applicate: ['003_merchant_pattern']`, poi `7 passed`.

- [ ] **Step 6: Commit**

```bash
git add src/budget/labeling sql/003_merchant_pattern.sql tests/test_patterns.py
git commit -m "feat: libreria di pattern merchant con matching per sottostringa"
```

---

### Task 7: Proposta di etichetta via API Anthropic

**Files:**
- Create: `src/budget/labeling/claude.py`
- Test: `tests/test_claude_labeling.py`

**Interfaces:**
- Consumes: `budget.taxonomy` (Task 1).
- Produces: `budget.labeling.claude.Proposta` (Pydantic `BaseModel` con `label: str`, `sottocategoria: str | None`, `motivazione: str`), `budget.labeling.claude.build_client(api_key: str) -> anthropic.Anthropic`, `budget.labeling.claude.propose_label(client, impresa: str) -> Proposta`.

Usa `client.messages.parse()` con un modello Pydantic: è la sostituzione supportata del prefill (rimosso su Opus 4.8) e garantisce che la risposta rispetti lo schema. `effort: "low"` perché è una classificazione breve.

- [ ] **Step 1: Scrivi il test che fallisce**

Il test non chiama la rete: inietta un client finto. Verifica ciò che ci interessa davvero — che il prompt contenga la tassonomia, che il modello sia quello giusto, che una proposta incoerente venga rifiutata.

`tests/test_claude_labeling.py`:

```python
from types import SimpleNamespace

import pytest

from budget.labeling.claude import Proposta, propose_label


class FakeMessages:
    def __init__(self, proposta):
        self.proposta = proposta
        self.chiamata = None

    def parse(self, **kwargs):
        self.chiamata = kwargs
        return SimpleNamespace(parsed_output=self.proposta)


class FakeClient:
    def __init__(self, proposta):
        self.messages = FakeMessages(proposta)


def test_ritorna_la_proposta_del_modello():
    client = FakeClient(Proposta(label="shopping", sottocategoria=None, motivazione="x"))
    assert propose_label(client, "ZALANDO SE").label == "shopping"


def test_usa_opus_4_8():
    client = FakeClient(Proposta(label="shopping", sottocategoria=None, motivazione="x"))
    propose_label(client, "ZALANDO SE")
    assert client.messages.chiamata["model"] == "claude-opus-4-8"


def test_il_prompt_contiene_la_tassonomia_e_il_merchant():
    client = FakeClient(Proposta(label="shopping", sottocategoria=None, motivazione="x"))
    propose_label(client, "ZALANDO SE")
    system = client.messages.chiamata["system"]
    assert "lifestyle" in system and "colazioni" in system
    assert "ZALANDO SE" in client.messages.chiamata["messages"][0]["content"]


def test_non_passa_parametri_di_sampling():
    client = FakeClient(Proposta(label="shopping", sottocategoria=None, motivazione="x"))
    propose_label(client, "ZALANDO SE")
    vietati = {"temperature", "top_p", "top_k"}
    assert vietati.isdisjoint(client.messages.chiamata)


def test_una_proposta_incoerente_solleva():
    client = FakeClient(Proposta(label="shopping", sottocategoria="cene", motivazione="x"))
    with pytest.raises(ValueError, match="non valida"):
        propose_label(client, "ZALANDO SE")
```

- [ ] **Step 2: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_claude_labeling.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.labeling.claude'`.

- [ ] **Step 3: Implementa `src/budget/labeling/claude.py`**

Nota sul prompt caching: il system prompt è di circa 300 token, ben sotto i 4096 minimi cacheabili su Opus 4.8. Aggiungere `cache_control` pagherebbe il premio di scrittura senza mai produrre una lettura. Non farlo.

```python
"""Proposta di etichetta per i merchant che nessun pattern locale riconosce."""

from __future__ import annotations

import anthropic
from pydantic import BaseModel

from budget import taxonomy

MODELLO = "claude-opus-4-8"


class Proposta(BaseModel):
    label: str
    sottocategoria: str | None
    motivazione: str


def _tassonomia_testuale() -> str:
    righe = []
    for label, figli in taxonomy.LABELS.items():
        if figli:
            righe.append(f"- {label} (sottocategorie: {', '.join(figli)})")
        else:
            righe.append(f"- {label} (nessuna sottocategoria: usa null)")
    return "\n".join(righe)


SYSTEM = f"""Classifichi transazioni bancarie di un budget personale italiano.

Tassonomia canonica, l'unica ammessa:
{_tassonomia_testuale()}

Regole:
- Se la label ha sottocategorie, scegline esattamente una.
- Se la label non ha sottocategorie, sottocategoria deve essere null.
- Non inventare label o sottocategorie fuori dalla lista.
- I nomi dei merchant arrivano sporchi (es. "PAYPAL *NETFLIX"): estrai il
  merchant reale prima di classificare.
- motivazione: una frase breve sul perche' di questa scelta.
"""


def build_client(api_key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key)


def propose_label(client: anthropic.Anthropic, impresa: str) -> Proposta:
    risposta = client.messages.parse(
        model=MODELLO,
        max_tokens=1024,
        output_config={"effort": "low"},
        system=SYSTEM,
        messages=[{"role": "user", "content": f"Merchant: {impresa}"}],
        output_format=Proposta,
    )
    proposta = risposta.parsed_output
    if not taxonomy.is_valid(proposta.label, proposta.sottocategoria):
        raise ValueError(
            f"Proposta non valida per {impresa!r}: "
            f"({proposta.label!r}, {proposta.sottocategoria!r})"
        )
    return proposta
```

- [ ] **Step 4: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_claude_labeling.py -v
```

Atteso: `5 passed`.

- [ ] **Step 5: Verifica una chiamata reale**

I test usano un client finto: serve un colpo vero per sapere che l'SDK è configurato.

```bash
.venv/Scripts/python -c "
from budget.config import load_settings
from budget.labeling.claude import build_client, propose_label
c = build_client(load_settings().anthropic_api_key)
print(propose_label(c, 'NETFLIX.COM AMSTERDAM'))
print(propose_label(c, 'MCFIT PALESTRA MILANO'))
"
```

Atteso: due proposte coerenti (`subscription svago` / `sport/health` + `palestra`). Se `messages.parse` non esiste, aggiorna l'SDK: `pip install -U anthropic`.

- [ ] **Step 6: Commit**

```bash
git add src/budget/labeling/claude.py tests/test_claude_labeling.py
git commit -m "feat: proposta di etichetta via API Anthropic con output strutturato"
```

---

### Task 8: Human-in-the-loop a terminale

**Files:**
- Create: `src/budget/labeling/interactive.py`
- Test: `tests/test_interactive.py`

**Interfaces:**
- Consumes: `budget.labeling.claude.Proposta` (Task 7), `budget.labeling.patterns.Pattern` (Task 6), `budget.taxonomy` (Task 1).
- Produces: `budget.labeling.interactive.conferma(impresa: str, proposta: Proposta, input_fn=input, print_fn=print) -> Pattern`.

`input_fn` e `print_fn` sono iniettabili: è ciò che rende il loop testabile senza terminale.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_interactive.py`:

```python
import pytest

from budget.labeling.claude import Proposta
from budget.labeling.interactive import conferma
from budget.labeling.patterns import Pattern


def _risposte(*valori):
    iteratore = iter(valori)
    return lambda _prompt="": next(iteratore)


def test_invio_accetta_la_proposta():
    proposta = Proposta(label="shopping", sottocategoria=None, motivazione="e-commerce")
    risultato = conferma(
        "ZALANDO SE", proposta, input_fn=_risposte("", "zalando"), print_fn=lambda *_: None
    )
    assert risultato == Pattern("zalando", "shopping", None)


def test_puo_correggere_la_label():
    proposta = Proposta(label="shopping", sottocategoria=None, motivazione="e-commerce")
    risultato = conferma(
        "IBS.IT",
        proposta,
        input_fn=_risposte("n", "libri/studio", "", "ibs.it"),
        print_fn=lambda *_: None,
    )
    assert risultato == Pattern("ibs.it", "libri/studio", None)


def test_chiede_la_sottocategoria_per_le_label_con_figli():
    proposta = Proposta(label="shopping", sottocategoria=None, motivazione="x")
    risultato = conferma(
        "MCFIT",
        proposta,
        input_fn=_risposte("n", "sport/health", "palestra", "mcfit"),
        print_fn=lambda *_: None,
    )
    assert risultato == Pattern("mcfit", "sport/health", "palestra")


def test_ripete_finche_la_label_non_e_valida():
    proposta = Proposta(label="shopping", sottocategoria=None, motivazione="x")
    risultato = conferma(
        "X",
        proposta,
        input_fn=_risposte("n", "criptovalute", "shopping", "x"),
        print_fn=lambda *_: None,
    )
    assert risultato.label == "shopping"


def test_il_pattern_vuoto_ricade_sul_merchant_intero():
    proposta = Proposta(label="shopping", sottocategoria=None, motivazione="x")
    risultato = conferma(
        "ZALANDO SE", proposta, input_fn=_risposte("", ""), print_fn=lambda *_: None
    )
    assert risultato.pattern == "zalando se"
```

- [ ] **Step 2: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_interactive.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.labeling.interactive'`.

- [ ] **Step 3: Implementa `src/budget/labeling/interactive.py`**

Il razionale del README: evitare che un'etichetta sbagliata si cristallizzi e si propaghi in silenzio. Solo le regole validate dall'utente entrano nella libreria.

```python
"""Conferma umana delle proposte di Claude, a terminale.

Solo le regole che l'utente approva entrano nella libreria di pattern.
Il volume di merchant nuovi e' basso (pochi al mese), quindi l'interattivita'
non pesa sul ciclo mensile.
"""

from __future__ import annotations

from collections.abc import Callable

from budget import taxonomy
from budget.labeling.claude import Proposta
from budget.labeling.patterns import Pattern


def _chiedi_label(input_fn: Callable[[str], str], print_fn: Callable[..., None]) -> str:
    while True:
        print_fn("Label ammesse: " + ", ".join(taxonomy.all_labels()))
        label = input_fn("Label: ").strip()
        if label in taxonomy.LABELS:
            return label
        print_fn(f"  '{label}' non e' una label valida. Riprova.")


def _chiedi_sottocategoria(
    label: str, input_fn: Callable[[str], str], print_fn: Callable[..., None]
) -> str | None:
    figli = taxonomy.LABELS[label]
    if not figli:
        return None
    while True:
        print_fn("Sottocategorie ammesse: " + ", ".join(figli))
        sub = input_fn("Sottocategoria: ").strip()
        if sub in figli:
            return sub
        print_fn(f"  '{sub}' non e' valida per {label}. Riprova.")


def conferma(
    impresa: str,
    proposta: Proposta,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[..., None] = print,
) -> Pattern:
    print_fn(f"\nMerchant sconosciuto: {impresa}")
    etichetta = proposta.label
    if proposta.sottocategoria:
        etichetta += f" / {proposta.sottocategoria}"
    print_fn(f"  Claude propone: {etichetta}  ({proposta.motivazione})")

    risposta = input_fn("  Confermi? [Invio = si', n = correggi]: ").strip().lower()
    if risposta == "n":
        label = _chiedi_label(input_fn, print_fn)
        sottocategoria = _chiedi_sottocategoria(label, input_fn, print_fn)
    else:
        label, sottocategoria = proposta.label, proposta.sottocategoria

    default = impresa.lower()
    pattern = input_fn(f"  Pattern da salvare [{default}]: ").strip().lower() or default
    return Pattern(pattern, label, sottocategoria).valida()
```

- [ ] **Step 4: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_interactive.py -v
```

Atteso: `5 passed`.

- [ ] **Step 5: Commit**

```bash
git add src/budget/labeling/interactive.py tests/test_interactive.py
git commit -m "feat: conferma interattiva delle proposte di etichetta"
```

---

### Task 9: Flusso 1 — script di import

**Files:**
- Create: `scripts/import_csv.py`

**Interfaces:**
- Consumes: `load_settings` (Task 0), `parse_revolut_csv` (Task 3), `connect` + `run_migrations` (Task 4), `insert_transazioni` (Task 5), `load_patterns` + `save_pattern` + `match_pattern` (Task 6), `build_client` + `propose_label` (Task 7), `conferma` (Task 8).
- Produces: nessuna interfaccia per task successive. È un entry point.

Lo script è sottile: nessuna business logic, solo orchestrazione. Ogni pezzo che chiama è già testato.

- [ ] **Step 1: Implementa `scripts/import_csv.py`**

```python
"""Flusso 1: import CSV Revolut, etichettatura ibrida, caricamento a DB.

Uso:  python scripts/import_csv.py
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from budget.config import load_settings
from budget.db import connect
from budget.labeling.claude import build_client, propose_label
from budget.labeling.interactive import conferma
from budget.labeling.patterns import load_patterns, match_pattern, save_pattern
from budget.migrate import run_migrations
from budget.parsers.revolut import parse_revolut_csv
from budget.repository import insert_transazioni


def main() -> int:
    settings = load_settings()

    csv_files = sorted(settings.inbox_dir.glob("*.csv"))
    if not csv_files:
        print(f"Nessun CSV in {settings.inbox_dir}. Depositane uno e rilancia.")
        return 1

    client = build_client(settings.anthropic_api_key)

    with connect(settings.supabase_dsn) as conn:
        run_migrations(conn, settings.sql_dir)
        patterns = load_patterns(conn)

        for percorso in csv_files:
            print(f"\n=== {percorso.name} ===")
            transazioni = parse_revolut_csv(percorso)
            print(f"{len(transazioni)} transazioni CARD_PAYMENT/COMPLETED")

            etichettate = []
            for tx in transazioni:
                trovato = match_pattern(tx.impresa, patterns)
                if trovato is None:
                    proposta = propose_label(client, tx.impresa)
                    nuovo = conferma(tx.impresa, proposta)
                    save_pattern(conn, nuovo)
                    conn.commit()
                    patterns.append(nuovo)
                    trovato = nuovo
                etichettate.append(trovato)

            inserite = insert_transazioni(
                conn,
                [
                    tx.etichettata(p.label, p.sottocategoria)
                    for tx, p in zip(transazioni, etichettate, strict=True)
                ],
            )
            conn.commit()
            duplicate = len(transazioni) - inserite
            print(f"Inserite {inserite}, gia' presenti {duplicate}")

            shutil.move(str(percorso), settings.processed_dir / percorso.name)
            print(f"Spostato in {settings.processed_dir}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Esegui il flusso su un CSV reale**

Deposita un export Revolut in `data/inbox/` e lancia:

```bash
.venv/Scripts/python scripts/import_csv.py
```

Atteso: lo script chiede conferma per ogni merchant nuovo, poi stampa `Inserite N, gia' presenti 0` e sposta il CSV in `data/processed/`.

- [ ] **Step 3: Verifica l'idempotenza end-to-end**

Questo è il criterio di successo #2 del README. Verificalo, non darlo per scontato.

```bash
cp data/processed/*.csv data/inbox/
.venv/Scripts/python scripts/import_csv.py
```

Atteso: `Inserite 0, gia' presenti N`, e **nessuna** domanda interattiva (tutti i merchant ora hanno un pattern).

- [ ] **Step 4: Commit**

```bash
git add scripts/import_csv.py
git commit -m "feat: script di import ed etichettatura (Flusso 1)"
```

---

### Task 10: Aggregazioni SQL

**Files:**
- Create: `src/budget/queries.py`
- Test: `tests/test_queries.py`

**Interfaces:**
- Consumes: `budget.taxonomy.ONE_SHOT_SUBCATEGORIES` (Task 1).
- Produces:
  - `budget.queries.RigaConfronto` (frozen dataclass: `label: str`, `previsto: Decimal`, `effettivo: Decimal`).
  - `confronto_mensile(conn, anno: int, mese: int) -> list[RigaConfronto]` — una riga per ogni label che appare nel budget o nelle spese del mese, ordinate per effettivo decrescente.
  - `storico_per_label(conn, anno: int, mese: int, n_mesi: int, escludi_one_shot: bool) -> list[dict]` — righe `{"anno", "mese", "label", "speso"}` per gli `n_mesi` **precedenti** a (anno, mese).

Tutte le somme sono `GROUP BY` in SQL: Python riceve risultati già compatti, come richiesto dal README §4.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_queries.py`:

```python
from datetime import datetime
from decimal import Decimal

import pytest

from budget.queries import confronto_mensile, storico_per_label
from budget.repository import save_budget

pytestmark = pytest.mark.db


def _spesa(conn, id_tx, data, importo, label, sottocategoria=None):
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO transazioni (id_transazione, conto_di_esecuzione,
                data_esecuzione, importo, impresa, valuta, label, sottocategoria)
            VALUES (%s, 'Current', %s, %s, 'X', 'EUR', %s, %s)
            """,
            (id_tx, data, Decimal(importo), label, sottocategoria),
        )


def test_confronto_somma_le_spese_del_mese(conn):
    _spesa(conn, "a", datetime(2026, 7, 5), "-30.00", "shopping")
    _spesa(conn, "b", datetime(2026, 7, 20), "-20.00", "shopping")
    save_budget(conn, 2026, 7, {"shopping": Decimal("60.00")})

    righe = confronto_mensile(conn, 2026, 7)
    assert righe == [
        type(righe[0])(label="shopping", previsto=Decimal("60.00"), effettivo=Decimal("50.00"))
    ]


def test_il_rimborso_abbassa_il_totale(conn):
    _spesa(conn, "a", datetime(2026, 7, 5), "-30.00", "shopping")
    _spesa(conn, "b", datetime(2026, 7, 6), "10.00", "shopping")  # reso
    righe = confronto_mensile(conn, 2026, 7)
    assert righe[0].effettivo == Decimal("20.00")


def test_esclude_i_mesi_adiacenti(conn):
    _spesa(conn, "a", datetime(2026, 6, 30, 23, 59), "-99.00", "shopping")
    _spesa(conn, "b", datetime(2026, 8, 1, 0, 0), "-99.00", "shopping")
    _spesa(conn, "c", datetime(2026, 7, 15), "-10.00", "shopping")
    righe = confronto_mensile(conn, 2026, 7)
    assert righe[0].effettivo == Decimal("10.00")


def test_una_label_a_budget_senza_spese_compare_con_effettivo_zero(conn):
    save_budget(conn, 2026, 7, {"tasse": Decimal("400.00")})
    righe = confronto_mensile(conn, 2026, 7)
    tasse = next(r for r in righe if r.label == "tasse")
    assert tasse.previsto == Decimal("400.00")
    assert tasse.effettivo == Decimal("0")


def test_una_spesa_senza_budget_compare_con_previsto_zero(conn):
    _spesa(conn, "a", datetime(2026, 7, 5), "-30.00", "shopping")
    righe = confronto_mensile(conn, 2026, 7)
    assert righe[0].previsto == Decimal("0")


def test_storico_prende_i_mesi_precedenti_non_quello_corrente(conn):
    _spesa(conn, "a", datetime(2026, 6, 5), "-10.00", "shopping")
    _spesa(conn, "b", datetime(2026, 7, 5), "-99.00", "shopping")
    righe = storico_per_label(conn, 2026, 7, n_mesi=4, escludi_one_shot=False)
    assert {(r["anno"], r["mese"]) for r in righe} == {(2026, 6)}


def test_storico_puo_escludere_le_sottocategorie_one_shot(conn):
    _spesa(conn, "a", datetime(2026, 6, 5), "-1200.00", "lifestyle", "vacanze")
    _spesa(conn, "b", datetime(2026, 6, 6), "-40.00", "lifestyle", "cene")
    righe = storico_per_label(conn, 2026, 7, n_mesi=4, escludi_one_shot=True)
    assert righe[0]["speso"] == Decimal("40.00")
```

- [ ] **Step 2: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_queries.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.queries'`.

- [ ] **Step 3: Implementa `src/budget/queries.py`**

`FULL OUTER JOIN` perché una label può avere budget senza spese (le tasse previste ma non ancora pagate) o spese senza budget (una categoria nuova).

```python
"""Estrazioni e totali: tutto in SQL, lato DB."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import psycopg

from budget import taxonomy

_CONFRONTO = """
WITH speso AS (
    SELECT label, SUM(-importo) AS effettivo
    FROM transazioni
    WHERE data_esecuzione >= make_timestamp(%(anno)s, %(mese)s, 1, 0, 0, 0)
      AND data_esecuzione <  make_timestamp(%(anno)s, %(mese)s, 1, 0, 0, 0)
                             + INTERVAL '1 month'
    GROUP BY label
),
previsto AS (
    SELECT label, importo AS previsto
    FROM budget
    WHERE anno = %(anno)s AND mese = %(mese)s
)
SELECT COALESCE(s.label, p.label)      AS label,
       COALESCE(p.previsto, 0)         AS previsto,
       COALESCE(s.effettivo, 0)        AS effettivo
FROM speso s
FULL OUTER JOIN previsto p ON p.label = s.label
ORDER BY effettivo DESC, label
"""

_STORICO = """
SELECT EXTRACT(YEAR  FROM data_esecuzione)::int AS anno,
       EXTRACT(MONTH FROM data_esecuzione)::int AS mese,
       label,
       SUM(-importo) AS speso
FROM transazioni
WHERE data_esecuzione >= make_timestamp(%(anno)s, %(mese)s, 1, 0, 0, 0)
                         - make_interval(months => %(n_mesi)s)
  AND data_esecuzione <  make_timestamp(%(anno)s, %(mese)s, 1, 0, 0, 0)
  AND (NOT %(escludi)s OR sottocategoria IS NULL OR NOT (sottocategoria = ANY(%(one_shot)s)))
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3
"""


@dataclass(frozen=True)
class RigaConfronto:
    label: str
    previsto: Decimal
    effettivo: Decimal

    @property
    def scarto(self) -> Decimal:
        return self.effettivo - self.previsto


def confronto_mensile(
    conn: psycopg.Connection, anno: int, mese: int
) -> list[RigaConfronto]:
    with conn.cursor() as cur:
        cur.execute(_CONFRONTO, {"anno": anno, "mese": mese})
        return [RigaConfronto(**riga) for riga in cur.fetchall()]


def storico_per_label(
    conn: psycopg.Connection,
    anno: int,
    mese: int,
    n_mesi: int,
    escludi_one_shot: bool,
) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(
            _STORICO,
            {
                "anno": anno,
                "mese": mese,
                "n_mesi": n_mesi,
                "escludi": escludi_one_shot,
                "one_shot": list(taxonomy.ONE_SHOT_SUBCATEGORIES),
            },
        )
        return cur.fetchall()
```

- [ ] **Step 4: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_queries.py -v
```

Atteso: `7 passed`.

- [ ] **Step 5: Commit**

```bash
git add src/budget/queries.py tests/test_queries.py
git commit -m "feat: aggregazioni mensili e storico per label in SQL"
```

---

### Task 11: Forecast con media ponderata

**Files:**
- Create: `src/budget/forecast.py`
- Test: `tests/test_forecast.py`

**Interfaces:**
- Consumes: `budget.taxonomy.SUBSCRIPTION_LABELS`, `MANUAL_ONLY_LABELS` (Task 1); l'output di `storico_per_label` (Task 10).
- Produces: `budget.forecast.PESI: dict[int, float]` e `genera_forecast(storico: list[dict], anno: int, mese: int) -> dict[str, Decimal]`.

`storico` è già filtrato dalle one-shot a monte (la query lo fa in SQL). Qui restano tre regole: subscription invariate, `MANUAL_ONLY_LABELS` a zero, tutto il resto in media ponderata.

I pesi sono una **prima taratura**, non un valore fissato: il README chiede di aggiustarli mese per mese confrontando forecast e consuntivo, finché la previsione non converge.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_forecast.py`:

```python
from decimal import Decimal

from budget.forecast import PESI, genera_forecast


def _riga(anno, mese, label, speso):
    return {"anno": anno, "mese": mese, "label": label, "speso": Decimal(speso)}


def test_i_pesi_favoriscono_i_mesi_recenti():
    assert PESI[1] > PESI[2] > PESI[3] > PESI[4]


def test_media_ponderata_su_quattro_mesi():
    storico = [
        _riga(2026, 3, "shopping", "100"),  # -4  peso 0.1
        _riga(2026, 4, "shopping", "100"),  # -3  peso 0.2
        _riga(2026, 5, "shopping", "100"),  # -2  peso 0.3
        _riga(2026, 6, "shopping", "200"),  # -1  peso 0.4
    ]
    forecast = genera_forecast(storico, 2026, 7)
    # 100*0.1 + 100*0.2 + 100*0.3 + 200*0.4 = 140
    assert forecast["shopping"] == Decimal("140.00")


def test_i_pesi_si_rinormalizzano_se_mancano_mesi():
    storico = [
        _riga(2026, 5, "shopping", "100"),  # -2  peso 0.3
        _riga(2026, 6, "shopping", "200"),  # -1  peso 0.4
    ]
    forecast = genera_forecast(storico, 2026, 7)
    # (100*0.3 + 200*0.4) / 0.7 = 157.14
    assert forecast["shopping"] == Decimal("157.14")


def test_le_subscription_restano_invariate_dall_ultimo_mese():
    storico = [
        _riga(2026, 5, "subscription svago", "10"),
        _riga(2026, 6, "subscription svago", "18"),
    ]
    forecast = genera_forecast(storico, 2026, 7)
    assert forecast["subscription svago"] == Decimal("18.00")


def test_le_tasse_sono_proposte_a_zero_per_l_inserimento_manuale():
    storico = [_riga(2026, 6, "tasse", "500")]
    forecast = genera_forecast(storico, 2026, 7)
    assert forecast["tasse"] == Decimal("0.00")


def test_il_cambio_anno_e_gestito():
    storico = [_riga(2025, 12, "shopping", "100")]
    forecast = genera_forecast(storico, 2026, 1)
    assert forecast["shopping"] == Decimal("100.00")


def test_storico_vuoto_da_forecast_vuoto():
    assert genera_forecast([], 2026, 7) == {}
```

- [ ] **Step 2: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_forecast.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.forecast'`.

- [ ] **Step 3: Implementa `src/budget/forecast.py`**

```python
"""Flusso 3: generazione del budget previsionale.

Media ponderata che pesa maggiormente i mesi recenti. I valori numerici dei
pesi NON sono definitivi: si parte da questa taratura e si aggiustano mese
per mese confrontando forecast e consuntivo, finche' la previsione converge.

Le sottocategorie one-shot (vacanze, eventi, esami, dentista) sono gia'
escluse a monte dalla query storico_per_label(escludi_one_shot=True).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

from budget import taxonomy

# offset in mesi (1 = ultimo mese chiuso) -> peso. Prima taratura, da affinare.
PESI: dict[int, float] = {1: 0.4, 2: 0.3, 3: 0.2, 4: 0.1}

_CENTESIMI = Decimal("0.01")


def _offset(anno_rif: int, mese_rif: int, anno: int, mese: int) -> int:
    return (anno_rif * 12 + mese_rif) - (anno * 12 + mese)


def _arrotonda(valore: Decimal) -> Decimal:
    return valore.quantize(_CENTESIMI, rounding=ROUND_HALF_UP)


def genera_forecast(
    storico: list[dict], anno: int, mese: int
) -> dict[str, Decimal]:
    if not storico:
        return {}

    df = pd.DataFrame(storico)
    df["offset"] = df.apply(
        lambda r: _offset(anno, mese, int(r["anno"]), int(r["mese"])), axis=1
    )
    df = df[df["offset"].isin(PESI)]

    forecast: dict[str, Decimal] = {}
    for label, gruppo in df.groupby("label"):
        if label in taxonomy.MANUAL_ONLY_LABELS:
            # Il codice non puo' prevederle: l'utente le inserisce nel passo interattivo.
            forecast[label] = Decimal("0.00")
        elif label in taxonomy.SUBSCRIPTION_LABELS:
            # Importi fissi: riporta l'ultimo mese disponibile, senza media.
            ultimo = gruppo.loc[gruppo["offset"].idxmin()]
            forecast[label] = _arrotonda(Decimal(ultimo["speso"]))
        else:
            numeratore = sum(
                Decimal(r["speso"]) * Decimal(str(PESI[r["offset"]]))
                for _, r in gruppo.iterrows()
            )
            denominatore = sum(
                Decimal(str(PESI[o])) for o in gruppo["offset"].unique()
            )
            forecast[label] = _arrotonda(numeratore / denominatore)

    return forecast
```

- [ ] **Step 4: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_forecast.py -v
```

Atteso: `7 passed`.

- [ ] **Step 5: Commit**

```bash
git add src/budget/forecast.py tests/test_forecast.py
git commit -m "feat: forecast con media ponderata, subscription invariate, tasse manuali"
```

---

### Task 12: Rendering HTML e grafici

**Files:**
- Create: `src/budget/render.py`, `src/budget/templates/dashboard.html.j2`
- Test: `tests/test_render.py`

**Interfaces:**
- Consumes: `budget.queries.RigaConfronto` (Task 10).
- Produces: `budget.render.render_dashboard(righe: Sequence[RigaConfronto], anno: int, mese: int, sintesi: str, output_dir: Path) -> Path`.

**Scelte di visualizzazione.** Il confronto previsto-vs-effettivo per label è un confronto di *magnitudine* tra due serie sulle stesse categorie: barre raggruppate, un solo asse Y (mai due scale). Due serie → legenda sempre presente, quindi l'identità non è mai affidata al solo colore. Slot categorici 1 e 2 della palette validata: blu `#2a78d6` (previsto) e aqua `#1baf7a` (effettivo). L'aqua sta sotto 3:1 di contrasto sulla superficie chiara, quindi si applica la *relief rule*: la dashboard include sempre la tabella dei valori sotto il grafico. Estremi delle barre arrotondati a 4px ancorati alla baseline, griglia recessiva, tooltip su hover.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_render.py`:

```python
import json
import re
from decimal import Decimal

from budget.queries import RigaConfronto
from budget.render import render_dashboard

RIGHE = [
    RigaConfronto("shopping", Decimal("60.00"), Decimal("80.00")),
    RigaConfronto("lifestyle", Decimal("200.00"), Decimal("150.00")),
]


def test_scrive_un_file_html(tmp_path):
    percorso = render_dashboard(RIGHE, 2026, 7, "Sintesi di prova.", tmp_path)
    assert percorso.exists()
    assert percorso.name == "dashboard-2026-07.html"


def test_inietta_i_dati_come_json_valido(tmp_path):
    html = render_dashboard(RIGHE, 2026, 7, "x", tmp_path).read_text(encoding="utf-8")
    match = re.search(r'id="chart-data"[^>]*>(.*?)</script>', html, re.S)
    dati = json.loads(match.group(1))
    assert dati["labels"] == ["shopping", "lifestyle"]
    assert dati["previsto"] == [60.0, 200.0]
    assert dati["effettivo"] == [80.0, 150.0]


def test_include_la_tabella_dei_valori(tmp_path):
    # relief rule: l'aqua e' sotto 3:1 su superficie chiara, i valori
    # devono essere leggibili anche senza distinguere i colori.
    html = render_dashboard(RIGHE, 2026, 7, "x", tmp_path).read_text(encoding="utf-8")
    assert "<table" in html
    assert "80,00" in html or "80.00" in html


def test_include_la_sintesi_narrativa(tmp_path):
    html = render_dashboard(RIGHE, 2026, 7, "Le cene sono in aumento.", tmp_path).read_text(
        encoding="utf-8"
    )
    assert "Le cene sono in aumento." in html


def test_include_la_legenda_per_due_serie(tmp_path):
    html = render_dashboard(RIGHE, 2026, 7, "x", tmp_path).read_text(encoding="utf-8")
    assert "legend" in html


def test_i_totali_sono_corretti(tmp_path):
    html = render_dashboard(RIGHE, 2026, 7, "x", tmp_path).read_text(encoding="utf-8")
    assert "260,00" in html  # previsto totale
    assert "230,00" in html  # effettivo totale
```

- [ ] **Step 2: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_render.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.render'`.

- [ ] **Step 3: Scrivi `src/budget/templates/dashboard.html.j2`**

```html
<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Budget {{ mese_nome }} {{ anno }}</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<style>
  :root {
    --surface-1: #fcfcfb;
    --page: #f9f9f7;
    --text-primary: #0b0b0b;
    --text-secondary: #52514e;
    --muted: #898781;
    --grid: #e1e0d9;
    --baseline: #c3c2b7;
    --series-previsto: #2a78d6;
    --series-effettivo: #1baf7a;
    --critical: #d03b3b;
    --good: #006300;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --surface-1: #1a1a19;
      --page: #0d0d0d;
      --text-primary: #ffffff;
      --text-secondary: #c3c2b7;
      --grid: #2c2c2a;
      --baseline: #383835;
      --series-previsto: #3987e5;
      --series-effettivo: #199e70;
      --critical: #e34948;
      --good: #0ca30c;
    }
  }
  body {
    margin: 0; padding: 2rem;
    background: var(--page); color: var(--text-primary);
    font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  }
  main { max-width: 900px; margin: 0 auto; }
  h1 { font-size: 1.5rem; margin: 0 0 .25rem; }
  .sommario { color: var(--text-secondary); margin: 0 0 2rem; }
  section {
    background: var(--surface-1); border-radius: 12px; padding: 1.5rem;
    margin-bottom: 1.5rem; border: 1px solid var(--baseline);
  }
  h2 { font-size: 1rem; margin: 0 0 1rem; color: var(--text-secondary); font-weight: 600; }
  .sintesi p { line-height: 1.6; margin: 0 0 1rem; }
  .sintesi p:last-child { margin-bottom: 0; }
  table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
  th, td { text-align: right; padding: .5rem .75rem; border-bottom: 1px solid var(--grid); }
  th:first-child, td:first-child { text-align: left; font-variant-numeric: normal; }
  th { color: var(--muted); font-weight: 500; font-size: .85rem; }
  tfoot td { font-weight: 600; border-bottom: none; border-top: 2px solid var(--baseline); }
  .sopra { color: var(--critical); }
  .sotto { color: var(--good); }
  .grafico { position: relative; height: 380px; }
</style>
</head>
<body>
<main>
  <h1>Budget {{ mese_nome }} {{ anno }}</h1>
  <p class="sommario">
    Previsto {{ totale_previsto }} &middot; Effettivo {{ totale_effettivo }}
  </p>

  <section>
    <h2>Previsto vs effettivo per categoria</h2>
    <div class="grafico"><canvas id="confronto"></canvas></div>
  </section>

  <section>
    <h2>Dettaglio</h2>
    <table>
      <thead>
        <tr><th>Categoria</th><th>Previsto</th><th>Effettivo</th><th>Scarto</th></tr>
      </thead>
      <tbody>
        {% for r in righe %}
        <tr>
          <td>{{ r.label }}</td>
          <td>{{ r.previsto | euro }}</td>
          <td>{{ r.effettivo | euro }}</td>
          <td class="{{ 'sopra' if r.scarto > 0 else 'sotto' }}">{{ r.scarto | euro }}</td>
        </tr>
        {% endfor %}
      </tbody>
      <tfoot>
        <tr>
          <td>Totale</td>
          <td>{{ totale_previsto }}</td>
          <td>{{ totale_effettivo }}</td>
          <td class="{{ 'sopra' if scarto_totale > 0 else 'sotto' }}">{{ scarto_totale | euro }}</td>
        </tr>
      </tfoot>
    </table>
  </section>

  <section class="sintesi">
    <h2>Sintesi del mese</h2>
    {% for paragrafo in sintesi.split("\n\n") %}<p>{{ paragrafo }}</p>{% endfor %}
  </section>
</main>

<script type="application/json" id="chart-data">{{ dati_grafico | tojson }}</script>
<script>
const dati = JSON.parse(document.getElementById("chart-data").textContent);
const stile = getComputedStyle(document.documentElement);
const v = (nome) => stile.getPropertyValue(nome).trim();

new Chart(document.getElementById("confronto"), {
  type: "bar",
  data: {
    labels: dati.labels,
    datasets: [
      { label: "Previsto", data: dati.previsto,  backgroundColor: v("--series-previsto") },
      { label: "Effettivo", data: dati.effettivo, backgroundColor: v("--series-effettivo") },
    ],
  },
  options: {
    maintainAspectRatio: false,
    borderRadius: 4,
    borderSkipped: "bottom",
    barPercentage: 0.8,
    plugins: {
      legend: { position: "top", align: "start", labels: { color: v("--text-secondary"), boxWidth: 12 } },
      tooltip: {
        callbacks: {
          label: (c) => `${c.dataset.label}: ${c.parsed.y.toLocaleString("it-IT", {style: "currency", currency: "EUR"})}`,
        },
      },
    },
    scales: {
      x: { grid: { display: false }, border: { color: v("--baseline") }, ticks: { color: v("--muted") } },
      y: {
        beginAtZero: true,
        grid: { color: v("--grid"), drawTicks: false },
        border: { display: false },
        ticks: { color: v("--muted"), callback: (val) => val.toLocaleString("it-IT") + " €" },
      },
    },
  },
});
</script>
</body>
</html>
```

- [ ] **Step 4: Implementa `src/budget/render.py`**

```python
"""Rendering della dashboard HTML."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from budget.queries import RigaConfronto

_TEMPLATES = Path(__file__).parent / "templates"

_MESI = (
    "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
    "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre",
)


def _euro(valore: Decimal) -> str:
    testo = f"{valore:,.2f}".replace(",", " ").replace(".", ",")
    return f"{testo} €"


def _environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(_TEMPLATES),
        autoescape=select_autoescape(["html"]),
    )
    env.filters["euro"] = _euro
    return env


def render_dashboard(
    righe: Sequence[RigaConfronto],
    anno: int,
    mese: int,
    sintesi: str,
    output_dir: Path,
) -> Path:
    totale_previsto = sum((r.previsto for r in righe), Decimal("0"))
    totale_effettivo = sum((r.effettivo for r in righe), Decimal("0"))

    html = _environment().get_template("dashboard.html.j2").render(
        righe=righe,
        anno=anno,
        mese_nome=_MESI[mese - 1],
        sintesi=sintesi,
        totale_previsto=_euro(totale_previsto),
        totale_effettivo=_euro(totale_effettivo),
        scarto_totale=totale_effettivo - totale_previsto,
        dati_grafico={
            "labels": [r.label for r in righe],
            "previsto": [float(r.previsto) for r in righe],
            "effettivo": [float(r.effettivo) for r in righe],
        },
    )

    percorso = Path(output_dir) / f"dashboard-{anno}-{mese:02d}.html"
    percorso.write_text(html, encoding="utf-8")
    return percorso
```

- [ ] **Step 5: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_render.py -v
```

Atteso: `6 passed`.

- [ ] **Step 6: Apri l'HTML e guardalo**

Il validator controlla i colori, non il layout. Genera una dashboard e aprila.

```bash
.venv/Scripts/python -c "
from decimal import Decimal
from pathlib import Path
from budget.queries import RigaConfronto
from budget.render import render_dashboard
righe = [
    RigaConfronto('lifestyle', Decimal('300.00'), Decimal('412.50')),
    RigaConfronto('shopping', Decimal('150.00'), Decimal('89.90')),
    RigaConfronto('sport/health', Decimal('80.00'), Decimal('80.00')),
    RigaConfronto('subscription svago', Decimal('18.00'), Decimal('18.00')),
]
print(render_dashboard(righe, 2026, 7, 'Prova.\n\nSecondo paragrafo.', Path('output')))
"
start output/dashboard-2026-07.html
```

Controlla a occhio: etichette dell'asse X non sovrapposte, barre non tagliate, nessuno scroll orizzontale, legenda leggibile. Prova anche il tema scuro del sistema operativo.

- [ ] **Step 7: Commit**

```bash
git add src/budget/render.py src/budget/templates tests/test_render.py
git commit -m "feat: dashboard HTML con grafico a barre raggruppate e tabella dei valori"
```

---

### Task 13: Sintesi narrativa

**Files:**
- Create: `src/budget/narrative.py`
- Test: `tests/test_narrative.py`

**Interfaces:**
- Consumes: `budget.queries.RigaConfronto` (Task 10) e l'output di `storico_per_label` (Task 10).
- Produces: `budget.narrative.genera_sintesi(client, righe: Sequence[RigaConfronto], storico: list[dict], anno: int, mese: int) -> str`.

Il README §9 è esplicito: commento **descrittivo, non prescrittivo**. Niente consigli, niente alert. Il modello riceve anche i totali storici per label, così può cogliere i trend («cene in aumento per il terzo mese di fila») e non solo la fotografia del mese.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_narrative.py`:

```python
from decimal import Decimal
from types import SimpleNamespace

from budget.narrative import genera_sintesi
from budget.queries import RigaConfronto

RIGHE = [RigaConfronto("lifestyle", Decimal("300.00"), Decimal("412.50"))]
STORICO = [
    {"anno": 2026, "mese": 5, "label": "lifestyle", "speso": Decimal("280.00")},
    {"anno": 2026, "mese": 6, "label": "lifestyle", "speso": Decimal("350.00")},
]


class FakeMessages:
    def __init__(self):
        self.chiamata = None

    def create(self, **kwargs):
        self.chiamata = kwargs
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="Le cene sono in aumento.")]
        )


class FakeClient:
    def __init__(self):
        self.messages = FakeMessages()


def test_ritorna_il_testo_del_modello():
    assert genera_sintesi(FakeClient(), RIGHE, STORICO, 2026, 7) == "Le cene sono in aumento."


def test_usa_opus_4_8():
    client = FakeClient()
    genera_sintesi(client, RIGHE, STORICO, 2026, 7)
    assert client.messages.chiamata["model"] == "claude-opus-4-8"


def test_il_prompt_contiene_confronto_e_storico():
    client = FakeClient()
    genera_sintesi(client, RIGHE, STORICO, 2026, 7)
    contenuto = client.messages.chiamata["messages"][0]["content"]
    assert "412.50" in contenuto and "300.00" in contenuto
    assert "280.00" in contenuto and "350.00" in contenuto


def test_il_system_vieta_i_consigli():
    client = FakeClient()
    genera_sintesi(client, RIGHE, STORICO, 2026, 7)
    system = client.messages.chiamata["system"].lower()
    assert "descrittiv" in system
    assert "consigli" in system


def test_non_passa_parametri_di_sampling():
    client = FakeClient()
    genera_sintesi(client, RIGHE, STORICO, 2026, 7)
    assert {"temperature", "top_p", "top_k"}.isdisjoint(client.messages.chiamata)


def test_ignora_i_blocchi_non_testuali():
    client = FakeClient()

    def create(**kwargs):
        client.messages.chiamata = kwargs
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text="Testo finale."),
            ]
        )

    client.messages.create = create
    assert genera_sintesi(client, RIGHE, STORICO, 2026, 7) == "Testo finale."
```

- [ ] **Step 2: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_narrative.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.narrative'`.

- [ ] **Step 3: Implementa `src/budget/narrative.py`**

`thinking` adattivo con `effort: "medium"`: è un compito di scrittura, non una classificazione. I blocchi `thinking` arrivano con testo vuoto (default `display: "omitted"` su Opus 4.8), quindi vanno filtrati per tipo prima di leggere il testo.

```python
"""Flusso 4: sintesi narrativa del mese, prodotta da Claude."""

from __future__ import annotations

from collections.abc import Sequence

import anthropic

from budget.queries import RigaConfronto

MODELLO = "claude-opus-4-8"

SYSTEM = """Scrivi il commento narrativo di una dashboard di budget personale.

Il registro e' descrittivo, non prescrittivo: racconta dove si e' rientrati nel
budget, dove si e' sforato, cosa spicca, e quali tendenze emergono confrontando
il mese corrente con i precedenti.

Non dare consigli, non suggerire azioni correttive, non emettere alert.
Non dire all'utente cosa dovrebbe fare.

Due o tre paragrafi in italiano, separati da una riga vuota. Prosa scorrevole,
niente elenchi puntati, niente titoli. Cita gli importi in euro."""


def _blocco_confronto(righe: Sequence[RigaConfronto]) -> str:
    return "\n".join(
        f"- {r.label}: previsto {r.previsto}, effettivo {r.effettivo}, "
        f"scarto {r.scarto:+}"
        for r in righe
    )


def _blocco_storico(storico: list[dict]) -> str:
    if not storico:
        return "(nessun dato storico disponibile)"
    return "\n".join(
        f"- {r['anno']}-{r['mese']:02d} {r['label']}: {r['speso']}" for r in storico
    )


def genera_sintesi(
    client: anthropic.Anthropic,
    righe: Sequence[RigaConfronto],
    storico: list[dict],
    anno: int,
    mese: int,
) -> str:
    prompt = f"""Mese di riferimento: {anno}-{mese:02d}

Confronto previsto vs effettivo del mese corrente:
{_blocco_confronto(righe)}

Totali per label dei mesi precedenti:
{_blocco_storico(storico)}"""

    risposta = client.messages.create(
        model=MODELLO,
        max_tokens=2000,
        thinking={"type": "adaptive"},
        output_config={"effort": "medium"},
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    return "\n".join(b.text for b in risposta.content if b.type == "text").strip()
```

- [ ] **Step 4: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_narrative.py -v
```

Atteso: `6 passed`.

- [ ] **Step 5: Commit**

```bash
git add src/budget/narrative.py tests/test_narrative.py
git commit -m "feat: sintesi narrativa descrittiva del mese"
```

---

### Task 14: Flusso 2+4 — script di analisi mensile

**Files:**
- Create: `scripts/analyze_month.py`

**Interfaces:**
- Consumes: `load_settings` (Task 0), `connect` (Task 4), `confronto_mensile` + `storico_per_label` (Task 10), `build_client` (Task 7), `genera_sintesi` (Task 13), `render_dashboard` (Task 12).
- Produces: nessuna. Entry point.

- [ ] **Step 1: Implementa `scripts/analyze_month.py`**

```python
"""Flussi 2 e 4: analisi del mese e dashboard con sintesi narrativa.

Uso:  python scripts/analyze_month.py            # mese corrente
      python scripts/analyze_month.py 2026 06    # mese specifico
"""

from __future__ import annotations

import sys
from datetime import date

from budget.config import load_settings
from budget.db import connect
from budget.labeling.claude import build_client
from budget.narrative import genera_sintesi
from budget.queries import confronto_mensile, storico_per_label
from budget.render import render_dashboard


def _periodo(argv: list[str]) -> tuple[int, int]:
    if len(argv) == 3:
        return int(argv[1]), int(argv[2])
    oggi = date.today()
    return oggi.year, oggi.month


def main(argv: list[str]) -> int:
    anno, mese = _periodo(argv)
    settings = load_settings()

    with connect(settings.supabase_dsn) as conn:
        righe = confronto_mensile(conn, anno, mese)
        if not righe:
            print(f"Nessun dato per {anno}-{mese:02d}. Hai importato il CSV?")
            return 1
        storico = storico_per_label(conn, anno, mese, n_mesi=6, escludi_one_shot=False)

    print(f"Analisi {anno}-{mese:02d}: {len(righe)} categorie")
    print("Generazione della sintesi narrativa...")
    sintesi = genera_sintesi(
        build_client(settings.anthropic_api_key), righe, storico, anno, mese
    )

    percorso = render_dashboard(righe, anno, mese, sintesi, settings.output_dir)
    print(f"Dashboard: {percorso}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
```

- [ ] **Step 2: Esegui lo script sul mese importato**

```bash
.venv/Scripts/python scripts/analyze_month.py
start output/dashboard-*.html
```

Atteso: la dashboard si apre con i dati reali, il grafico e la sintesi narrativa. Verifica che la sintesi sia descrittiva (nessun «dovresti», nessun consiglio) — se non lo è, il fix è nel `SYSTEM` di `narrative.py`, non nello script.

- [ ] **Step 3: Commit**

```bash
git add scripts/analyze_month.py
git commit -m "feat: script di analisi mensile e dashboard (Flussi 2 e 4)"
```

---

### Task 15: Flusso 3 — script di generazione budget

**Files:**
- Create: `scripts/generate_budget.py`, `src/budget/templates/budget.html.j2`
- Modify: `src/budget/render.py` (aggiungi `render_budget`)
- Test: `tests/test_render.py` (aggiungi i test di `render_budget`)

**Interfaces:**
- Consumes: `storico_per_label` (Task 10), `genera_forecast` (Task 11), `save_budget` (Task 5), `taxonomy` (Task 1).
- Produces: `budget.render.render_budget(voci: Mapping[str, Decimal], anno: int, mese: int, output_dir: Path) -> Path`.

- [ ] **Step 1: Scrivi il test che fallisce**

Aggiungi in coda a `tests/test_render.py`:

```python
from decimal import Decimal

from budget.render import render_budget


def test_render_budget_scrive_il_file(tmp_path):
    percorso = render_budget({"shopping": Decimal("150.00")}, 2026, 8, tmp_path)
    assert percorso.name == "budget-2026-08.html"
    html = percorso.read_text(encoding="utf-8")
    assert "shopping" in html
    assert "150,00" in html
```

- [ ] **Step 2: Esegui il test e verifica che fallisca**

```bash
.venv/Scripts/python -m pytest tests/test_render.py::test_render_budget_scrive_il_file -v
```

Atteso: FAIL con `ImportError: cannot import name 'render_budget'`.

- [ ] **Step 3: Scrivi `src/budget/templates/budget.html.j2`**

Una tabella, non un grafico: un budget è una lista di importi preventivati, non un confronto. Il grafico arriverà a fine mese con la dashboard.

```html
<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Budget previsionale {{ mese_nome }} {{ anno }}</title>
<style>
  :root {
    --surface-1: #fcfcfb; --page: #f9f9f7;
    --text-primary: #0b0b0b; --text-secondary: #52514e;
    --muted: #898781; --grid: #e1e0d9; --baseline: #c3c2b7;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --surface-1: #1a1a19; --page: #0d0d0d;
      --text-primary: #ffffff; --text-secondary: #c3c2b7;
      --grid: #2c2c2a; --baseline: #383835;
    }
  }
  body {
    margin: 0; padding: 2rem; background: var(--page); color: var(--text-primary);
    font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  }
  main { max-width: 640px; margin: 0 auto; }
  h1 { font-size: 1.5rem; margin: 0 0 1.5rem; }
  section {
    background: var(--surface-1); border-radius: 12px; padding: 1.5rem;
    border: 1px solid var(--baseline);
  }
  table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
  th, td { text-align: right; padding: .5rem .75rem; border-bottom: 1px solid var(--grid); }
  th:first-child, td:first-child { text-align: left; font-variant-numeric: normal; }
  th { color: var(--muted); font-weight: 500; font-size: .85rem; }
  tfoot td { font-weight: 600; border-bottom: none; border-top: 2px solid var(--baseline); }
</style>
</head>
<body>
<main>
  <h1>Budget previsionale &mdash; {{ mese_nome }} {{ anno }}</h1>
  <section>
    <table>
      <thead><tr><th>Categoria</th><th>Importo previsto</th></tr></thead>
      <tbody>
        {% for label, importo in voci %}
        <tr><td>{{ label }}</td><td>{{ importo | euro }}</td></tr>
        {% endfor %}
      </tbody>
      <tfoot><tr><td>Totale</td><td>{{ totale | euro }}</td></tr></tfoot>
    </table>
  </section>
</main>
</body>
</html>
```

- [ ] **Step 4: Aggiungi `render_budget` a `src/budget/render.py`**

In coda al file:

```python
def render_budget(
    voci: "Mapping[str, Decimal]", anno: int, mese: int, output_dir: Path
) -> Path:
    ordinate = sorted(voci.items(), key=lambda kv: kv[1], reverse=True)
    html = _environment().get_template("budget.html.j2").render(
        voci=ordinate,
        anno=anno,
        mese_nome=_MESI[mese - 1],
        totale=sum(voci.values(), Decimal("0")),
    )
    percorso = Path(output_dir) / f"budget-{anno}-{mese:02d}.html"
    percorso.write_text(html, encoding="utf-8")
    return percorso
```

Aggiungi `Mapping` all'import in cima al file: `from collections.abc import Mapping, Sequence`.

- [ ] **Step 5: Esegui i test e verifica che passino**

```bash
.venv/Scripts/python -m pytest tests/test_render.py -v
```

Atteso: `7 passed`.

- [ ] **Step 6: Implementa `scripts/generate_budget.py`**

```python
"""Flusso 3: generazione del budget previsionale. Lancio manuale a inizio mese.

Uso:  python scripts/generate_budget.py            # mese corrente
      python scripts/generate_budget.py 2026 08    # mese specifico
"""

from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal, InvalidOperation

from budget import taxonomy
from budget.config import load_settings
from budget.db import connect
from budget.forecast import genera_forecast
from budget.queries import storico_per_label
from budget.render import render_budget
from budget.repository import save_budget


def _periodo(argv: list[str]) -> tuple[int, int]:
    if len(argv) == 3:
        return int(argv[1]), int(argv[2])
    oggi = date.today()
    return oggi.year, oggi.month


def _rivedi(voci: dict[str, Decimal]) -> dict[str, Decimal]:
    """Human-in-the-loop: spese preventivate che il codice non puo' prevedere."""
    print("\nProposta del forecast:")
    for label in taxonomy.all_labels():
        proposto = voci.get(label, Decimal("0.00"))
        nota = "  <- da inserire a mano" if label in taxonomy.MANUAL_ONLY_LABELS else ""
        print(f"  {label:<26} {proposto:>10}{nota}")

    print("\nInvio per accettare, oppure digita il nuovo importo.")
    riviste: dict[str, Decimal] = {}
    for label in taxonomy.all_labels():
        proposto = voci.get(label, Decimal("0.00"))
        while True:
            risposta = input(f"  {label} [{proposto}]: ").strip().replace(",", ".")
            if not risposta:
                riviste[label] = proposto
                break
            try:
                riviste[label] = Decimal(risposta).quantize(Decimal("0.01"))
                break
            except InvalidOperation:
                print("    Importo non valido. Riprova.")
    return riviste


def main(argv: list[str]) -> int:
    anno, mese = _periodo(argv)
    settings = load_settings()

    with connect(settings.supabase_dsn) as conn:
        storico = storico_per_label(conn, anno, mese, n_mesi=4, escludi_one_shot=True)
        if not storico:
            print(f"Nessuno storico nei 4 mesi prima di {anno}-{mese:02d}.")
            print("Il forecast partira' da zero: inserisci gli importi a mano.")

        voci = _rivedi(genera_forecast(storico, anno, mese))
        save_budget(conn, anno, mese, voci)
        conn.commit()

    percorso = render_budget(voci, anno, mese, settings.output_dir)
    print(f"\nBudget salvato a DB. HTML: {percorso}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
```

- [ ] **Step 7: Esegui il ciclo mensile completo**

Questo è il criterio di successo #1 del README: il ciclo si chiude in un'unica sessione da terminale.

```bash
.venv/Scripts/python scripts/generate_budget.py
.venv/Scripts/python scripts/analyze_month.py
start output/dashboard-*.html
```

Atteso: il budget viene proposto, corretto interattivamente, salvato; la dashboard mostra ora sia `previsto` che `effettivo` (prima il previsto era 0 ovunque).

- [ ] **Step 8: Esegui l'intera suite**

```bash
.venv/Scripts/python -m pytest -v
```

Atteso: tutti i test passano. Riporta il numero esatto; se qualcosa fallisce, dillo con l'output, non aggirarlo.

- [ ] **Step 9: Commit**

```bash
git add scripts/generate_budget.py src/budget/render.py src/budget/templates/budget.html.j2 tests/test_render.py
git commit -m "feat: script di generazione budget con revisione interattiva (Flusso 3)"
```

---

## Copertura del README

| Sezione | Dove è implementata |
|---|---|
| §4 Architettura a tre livelli | SQL in `queries.py`, Python in `forecast.py`, HTML in `render.py` |
| §5 Schema dati | `sql/001`, `sql/002`; `analisi_mesi` fuori scope per decisione esplicita |
| §5 Idempotenza | `fingerprint.py` + `ON CONFLICT DO NOTHING` in `repository.py` |
| §5 Tassonomia in un punto unico | `taxonomy.py` + `tests/test_schema_taxonomy.py` |
| §6 Flusso 1 | Task 3, 6, 7, 8, 9 |
| §7 Flusso 2 | Task 10, 12, 14 |
| §8 Flusso 3 | Task 11, 15 |
| §9 Flusso 4 | Task 13, 14 |
| §10 Secondo parser | `parsers/base.Transazione` è il contratto; serve solo un nuovo modulo in `parsers/` |
| §10 Flag `one_shot` per transazione | Evoluzione: colonna booleana su `transazioni`, override di `ONE_SHOT_SUBCATEGORIES` |
| §11 Segreti | `config.py`, `.gitignore` |
| §12 Criteri di successo | #1 Task 15 Step 7 · #2 Task 9 Step 3 · #3 Task 6 · #4 `PESI` in `forecast.py` |

## Decisioni prese in fase di pianificazione

Queste sono scelte mie, non del README. Se una non convince, è il punto giusto dove intervenire.

1. **`analisi_mesi` non esiste.** Le transazioni sono la fonte di verità e il confronto è una query da millisecondi. Aggiungerla creerebbe una seconda fonte di verità da tenere coerente.
2. **La libreria di pattern vive a DB, non in un JSON.** È dato mutabile scritto dal flusso interattivo: in un file tracciato da git, ogni import sporcherebbe il working tree.
3. **`tasse` è proposta a zero dal forecast.** Il README dice che le tasse rientrano nel passo interattivo, non nella media. Ho reso la regola esplicita con `MANUAL_ONLY_LABELS` invece di lasciarla implicita.
4. **I test che toccano il DB usano Supabase reale con rollback.** Alternativa scartata: testcontainers, che richiede Docker su Windows per un progetto personale. Costo: i test `db` si saltano senza connessione.
5. **Il budget HTML è una tabella, non un grafico.** Un budget è una lista di importi preventivati; non c'è confronto da mostrare finché il mese non è chiuso.
