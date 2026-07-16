# Dashboard Budget Personale — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Costruire il sistema descritto in `README.md`: import CSV Revolut → etichettatura ibrida (pattern locali + API Anthropic con conferma umana) → PostgreSQL su Supabase → forecast in pandas → dashboard HTML con grafici e sintesi narrativa di Claude.

**Architecture:** Tre livelli con responsabilità nette. PostgreSQL (Supabase) persiste e aggrega: tutte le somme per label/mese sono `GROUP BY` in SQL. Python orchestra: parsing CSV, etichettatura, forecast con pandas, chiamate API. Jinja2 rende HTML statico con grafici Chart.js. Ogni flusso è uno script da terminale in `scripts/`, sottile: contiene solo orchestrazione e I/O interattivo, mai business logic (quella vive in `budget/` ed è testata senza terminale).

**Tech Stack:** Python 3.12 · psycopg 3 (connessione Postgres diretta) · pandas · anthropic SDK · Jinja2 · Chart.js via CDN · pytest.

## Global Constraints

- **Modello Claude:** `claude-sonnet-5` in ogni chiamata API. Mai date-suffix sull'ID. L'ID vive nell'unica costante `core.MODELLO`; i system prompt sono costanti di modulo (`labeling.SYSTEM`, `narrative.SYSTEM`). I test verificano la costante, non il literal: cambiare modello o prompt domani costa una modifica in un punto solo.
- **Sampling params:** niente `temperature`, `top_p`, `top_k` in nessuna chiamata (su Sonnet 5 i valori non di default vengono rifiutati con 400).
- **Prefill assistant rimosso:** l'ultimo turno `role: "assistant"` restituisce 400. Per output strutturato usare `client.messages.parse()` con un modello Pydantic.
- **Prompt caching:** NON aggiungere `cache_control` a nessuna chiamata. I system prompt del progetto (~300 token) sono sotto la soglia minima cacheabile: il marker pagherebbe solo il premio di scrittura senza mai produrre una lettura.
- **Chiave di idempotenza:** SHA-256 di `Started Date` (con ora) + importo + descrizione + prodotto + valuta, più un contatore di occorrenza. Colonna `id_transazione`, non `id_revolut` — il CSV Revolut non espone un ID.
- **Filtro parser:** importare solo righe con `Type ∈ {"Card Payment", "Card Refund"}` **e** `State = COMPLETED`. I `Topup` e gli altri movimenti tra tasche dell'utente si scartano. Un `Type` non previsto **solleva**, non viene ignorato: verificato su un export reale, i valori sono in title case con spazio (`Card Payment`), e i rimborsi sono un `Type` a sé con importo positivo — non `Card Payment` positivi.
- **Segno degli importi:** `importo` è salvato con il segno del CSV (negativo = spesa, positivo = rimborso). Ogni aggregazione di spesa usa `SUM(-importo)`.
- **Tassonomia:** `budget/core.py` è la fonte di verità unica. I CHECK constraint SQL la replicano; il test `tests/test_db.py` verifica che restino allineati, su tutte e tre le tabelle.
- **Segreti:** solo da `.env`, mai hardcoded, mai committati. `.env` esiste già con `ANTHROPIC_API_KEY`, `SUPABASE_DIRECT_CONNECTION`, `SUPABASE_SECRET_KEY`.
- **Decimali:** importi come `decimal.Decimal` in Python e `NUMERIC(10,2)` in Postgres. Mai `float` su denaro.
- **Palette grafici:** categorical slot 1 = `#2a78d6` (blu, "previsto"), slot 2 = `#1baf7a` (aqua, "effettivo"). Aqua è sotto 3:1 di contrasto su superficie chiara: si applica la *relief rule*, quindi la dashboard include sempre anche la tabella dei valori.

---

## File Structure

```
dashboard_budget_mensile/
├── .env                          # esiste già, mai committato
├── .gitignore
├── pyproject.toml
├── schema.sql                    # Task 4 — schema completo, riallineante
├── README.md
├── CLAUDE.md
├── data/                         # CSV Revolut depositati qui dall'utente
│   └── processed/                # CSV già importati, spostati qui
├── output/                       # HTML generati
├── budget/
│   ├── __init__.py
│   ├── core.py                   # Task 0–3 — config, tassonomia, modelli, fingerprint, parser
│   ├── db.py                     # Task 4, 5, 10 — connessione, schema, scritture, aggregazioni
│   ├── labeling.py               # Task 6, 7, 8 — pattern, proposta Claude, conferma umana
│   ├── forecast.py               # Task 11 — media ponderata pandas
│   ├── narrative.py              # Task 13 — sintesi narrativa Claude
│   ├── render.py                 # Task 12, 15 — Jinja2 → HTML
│   └── templates/
│       ├── dashboard.html.j2     # Task 12
│       └── budget.html.j2        # Task 15
├── scripts/
│   ├── import_csv.py             # Task 9  — Flusso 1
│   ├── analyze_month.py          # Task 14 — Flussi 2 e 4
│   └── generate_budget.py        # Task 15 — Flusso 3
└── tests/
    ├── conftest.py               # Task 4 — fixture DB con rollback
    ├── test_core.py              # Task 0–3
    ├── test_db.py                # Task 4, 5, 10
    ├── test_labeling.py          # Task 6, 7, 8
    ├── test_forecast.py          # Task 11
    ├── test_render.py            # Task 12, 15
    └── test_narrative.py         # Task 13
```

**Perché questa divisione.** Layout piatto: un modulo per responsabilità, nessun package annidato finché non serve. `core.py` è la radice del grafo delle dipendenze — non importa nulla del progetto e non tocca rete, DB o terminale, quindi fingerprint, parser e tassonomia restano testabili con test veloci e deterministici. `db.py` è l'unico modulo che tocca Postgres (connessione, schema, scritture, aggregazioni); `labeling.py` e `narrative.py` gli unici che chiamano l'API Anthropic. Gli script in `scripts/` non contengono logica: se domani arriva FastAPI (§10 del README), si scrivono nuovi entry point sopra gli stessi moduli senza toccarli.

**Modello e prompt modificabili in un punto solo.** L'ID del modello vive nell'unica costante `core.MODELLO`; i system prompt sono costanti a livello di modulo (`labeling.SYSTEM`, `narrative.SYSTEM`). I test verificano la costante, non il literal.

---

### Task 0–3: Nucleo puro — ✅ COMPLETATI

Consolidati in `budget/core.py` (commit `c3954dd`) e coperti da `tests/test_core.py`. Il codice nel repo fa fede. Interfacce che i task successivi consumano:

- `Settings` (frozen dataclass: `anthropic_api_key`, `supabase_dsn`, `data_dir: Path`, `output_dir: Path`, `schema_path: Path`) e `load_settings() -> Settings` — cerca `.env` in `BUDGET_ROOT` (default: root del repo), non risalendo dalla cwd, e non sovrascrive variabili già presenti nell'ambiente.
- Tassonomia: `LABELS`, `SUBSCRIPTION_LABELS`, `ONE_SHOT_SUBCATEGORIES`, `MANUAL_ONLY_LABELS`, `all_labels()`, `all_sottocategorie()`, `is_valid(label, sottocategoria)`.
  - ⚠️ **La tassonomia è cambiata dopo la stesura del piano** (2026-07-10): le label `shopping` e `libri/studio` sono state sostituite da `acquisti` con sottocategorie `libri, shopping, altro`; le sottocategorie sono un raffinamento opzionale (`is_valid` accetta una label con figli anche da sola). Fa fede `core.LABELS`; il razionale è in [`docs/superpowers/specs/2026-07-10-label-acquisti-design.md`](../specs/2026-07-10-label-acquisti-design.md). Gli snippet dei task 5–15 che usano `shopping`/`libri/studio` come label-campione sono illustrativi e superati: leggi i test nel repo.
- Modelli di dominio: `Transazione` (frozen, con `.etichettata(label, sottocategoria)`), `Pattern` (frozen, con `.valida()`), `RigaConfronto` (frozen, con proprietà `.scarto`).
- Idempotenza e parser: `row_fingerprint(...)`, `assign_ids(...)`, `parse_revolut_csv(path) -> list[Transazione]`.

Il parser importa `Type ∈ {"Card Payment", "Card Refund"}` (title case, verificato su export reale) con `State = COMPLETED`; un `Type` fuori da `TIPI_INCLUSI ∪ TIPI_ESCLUSI` solleva. Questa versione **sostituisce** quella preliminare del piano, che usava `CARD_PAYMENT` e trattava i rimborsi come pagamenti positivi in contraddizione con i Global Constraints: fa fede `core.py`.

---

### Task 4: Schema DB riallineante — ✅ COMPLETATO

**Files:**
- Create: `schema.sql`, `budget/db.py`, `tests/conftest.py`, `tests/test_db.py` — ✅ scritti

**Interfaces:**
- Consumes: `budget.core` (tassonomia, per i test di allineamento).
- Produces: `budget.db.connect(dsn: str) -> psycopg.Connection` (con `row_factory=dict_row`) e `budget.db.apply_schema(conn, schema_path: Path) -> None` (il commit resta al chiamante).

**Perché non ci sono migrazioni.** Un solo ambiente e un solo utente: il versionamento delle migrazioni non avrebbe consumatori. `schema.sql` è un file unico *riallineante*: i `CREATE TABLE IF NOT EXISTS` scattano solo alla prima esecuzione, ma i CHECK sulle label vivono fuori dai `CREATE`, come `DROP CONSTRAINT IF EXISTS` + `ADD CONSTRAINT` in coda al file. Riapplicare lo schema ricrea sempre i CHECK: una label aggiunta a `schema.sql` arriva anche a un DB già inizializzato. `DROP CONSTRAINT` elimina la regola, mai le righe; se una label rimossa è ancora in uso su righe esistenti, l'`ADD CONSTRAINT` fallisce e il DB resta com'era.

Lo schema contiene già tutte e tre le tabelle (`transazioni`, `budget`, `merchant_pattern`). Le liste di label replicano `core.LABELS` e `tests/test_db.py` verifica l'allineamento **su tutte e tre le tabelle**, non solo su `transazioni`: aggiungere una label a `core.py` senza aggiornare ogni lista in `schema.sql` fa fallire i test. Un test dedicato verifica anche la proprietà che regge il file unico: droppa un CHECK, riapplica lo schema nella stessa transazione e controlla che il vincolo sia tornato.

La fixture `conn` di `tests/conftest.py` apre una connessione e fa rollback a fine test: il DB è il Supabase vero, nessun test lascia righe. L'unico effetto persistente è l'applicazione dello schema, committata una volta per sessione. Senza `SUPABASE_DIRECT_CONNECTION` i test `db` si saltano.

- [x] **Step 1: `schema.sql`** — tre tabelle + CHECK riallineanti in coda.
- [x] **Step 2: `budget/db.py`** — `connect` e `apply_schema`.
- [x] **Step 3: `tests/conftest.py` e `tests/test_db.py`** — 10 test, marker `db`.
- [x] **Step 4: Credenziali reali in `.env`** — session pooler (IPv4, porta 5432), password URL-encoded nella URI; l'host diretto `db.<ref>.supabase.co` non risolve dalla rete di sviluppo (niente IPv6).
- [x] **Step 5: Esegui i test e verifica che passino**

```bash
.venv/Scripts/python -m pytest tests/test_db.py -v
```

Atteso: `10 passed`. ✔ Verificato il 2026-07-10: `10 passed`, tabelle vuote dopo il rollback.

- [x] **Step 6: Commit** — `e589511`

```bash
git add schema.sql budget/db.py tests/conftest.py tests/test_db.py
git commit -m "feat: schema Postgres riallineante e test di allineamento tassonomia"
```

---

### Task 5: Repository — insert idempotente — ✅ COMPLETATO

**Files:**
- Modify: `budget/db.py` (aggiungi le scritture)
- Test: aggiungi a `tests/test_db.py`

**Interfaces:**
- Consumes: `budget.core.Transazione` (Task 3), `budget.core.is_valid` (Task 1).
- Produces: `insert_transazioni(conn, transazioni: Sequence[Transazione]) -> int` (ritorna il numero di righe *effettivamente inserite*, scartando i duplicati) e `save_budget(conn, anno: int, mese: int, voci: Mapping[str, Decimal]) -> None`.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_db.py`:

```python
from datetime import datetime
from decimal import Decimal

import pytest

from budget.core import Transazione
from budget.db import insert_transazioni, save_budget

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
.venv/Scripts/python -m pytest tests/test_db.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.db'`.

- [ ] **Step 3: Aggiungi le scritture a `budget/db.py`**

`ON CONFLICT DO NOTHING` è ciò che rende vero il criterio di successo #2 del README: l'idempotenza diventa una proprietà garantita dal DB, non una speranza.

```python
# In coda a budget/db.py, che resta l'unico modulo a scrivere su Postgres.
# Nuovi import da aggiungere in testa al modulo:
from collections.abc import Mapping, Sequence
from decimal import Decimal

from budget import core
from budget.core import Transazione


def insert_transazioni(
    conn: psycopg.Connection, transazioni: Sequence[Transazione]
) -> int:
    for t in transazioni:
        if t.label is None:
            raise ValueError(f"Transazione {t.id_transazione} senza label")
        if not core.is_valid(t.label, t.sottocategoria):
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
.venv/Scripts/python -m pytest tests/test_db.py -v
```

Atteso: `5 passed`.

Se `test_reinserire_le_stesse_righe_non_crea_duplicati` fallisce perché `cur.rowcount` vale `-1`, verifica di essere su psycopg ≥ 3.2: è da quella versione che `executemany` popola `rowcount` con la somma delle righe effettivamente affette, che è esattamente ciò su cui si regge il conteggio dei duplicati.

- [ ] **Step 5: Commit**

```bash
git add budget/db.py tests/test_db.py
git commit -m "feat: repository con insert idempotente e salvataggio budget"
```

---

### Task 6: Libreria di pattern merchant→label — ✅ COMPLETATO

**Files:**
- Create: `budget/labeling.py`
- Test: `tests/test_labeling.py`

**Interfaces:**
- Consumes: `core.is_valid` (Task 1) e `core.Pattern` (già definita in `core.py`, con `.valida()`).
- Produces: `match_pattern(impresa: str, patterns: Sequence[Pattern]) -> Pattern | None`, `load_patterns(conn) -> list[Pattern]`, `save_pattern(conn, pattern: Pattern) -> None`.

**Perché la libreria vive a DB e non in un JSON.** È dato mutabile scritto dal flusso interattivo. In un JSON tracciato da git, ogni import sporcherebbe il working tree. Il DB è già la sede della persistenza e lo script ha già la connessione aperta.

- [ ] **Step 1: Verifica che la tabella esista**

La tabella `merchant_pattern` è già in `schema.sql` (Task 4), con il CHECK sulla label riallineato a ogni esecuzione: nessuna migrazione da scrivere.

- [ ] **Step 2: Scrivi il test che fallisce**

`tests/test_labeling.py`:

```python
import pytest

from budget.labeling import (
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
.venv/Scripts/python -m pytest tests/test_labeling.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.labeling'`.

- [ ] **Step 4: Implementa `budget/labeling.py`**

Il matching è per sottostringa perché i merchant nei CSV arrivano sporchi (`PAYPAL *NETFLIX`, `NETFLIX.COM AMSTERDAM`). Vince il pattern più lungo così che una regola specifica possa sovrascriverne una generica.

```python
"""Libreria locale di pattern merchant -> label.

Primo filtro dell'etichettatura ibrida: solo i merchant che nessun pattern
riconosce finiscono all'API Anthropic. A regime la libreria intercetta la
quasi totalita' delle transazioni, quindi il costo API tende a zero.
"""

from __future__ import annotations

from collections.abc import Sequence

import psycopg

from budget.core import Pattern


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


- [ ] **Step 5: Esegui i test**

```bash
.venv/Scripts/python -m pytest tests/test_labeling.py -v
```

Atteso: `7 passed`.

- [ ] **Step 6: Commit**

```bash
git add budget/labeling.py tests/test_labeling.py
git commit -m "feat: libreria di pattern merchant con matching per sottostringa"
```

---

### Task 7: Proposta di etichetta via API Anthropic — ✅ COMPLETATO

**Files:**
- Modify: `budget/core.py` (aggiungi la costante `MODELLO`), `budget/labeling.py` (aggiungi la proposta via API)
- Test: aggiungi a `tests/test_labeling.py`

**Interfaces:**
- Consumes: `budget.core` (Task 1).
- Produces: `budget.labeling.Proposta` (Pydantic `BaseModel` con `label: str`, `sottocategoria: str | None`, `motivazione: str`), `budget.labeling.build_client(api_key: str) -> anthropic.Anthropic`, `budget.labeling.propose_label(client, impresa: str) -> Proposta`.

Usa `client.messages.parse()` con un modello Pydantic: è la sostituzione supportata del prefill (non più supportato) e garantisce che la risposta rispetti lo schema. `effort: "low"` perché è una classificazione breve.

- [ ] **Step 1: Scrivi il test che fallisce**

Il test non chiama la rete: inietta un client finto. Verifica ciò che ci interessa davvero — che il prompt contenga la tassonomia, che il modello sia quello giusto, che una proposta incoerente venga rifiutata.

`tests/test_labeling.py`:

```python
from types import SimpleNamespace

import pytest

from budget import core
from budget.labeling import Proposta, propose_label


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


def test_usa_il_modello_condiviso():
    client = FakeClient(Proposta(label="shopping", sottocategoria=None, motivazione="x"))
    propose_label(client, "ZALANDO SE")
    assert client.messages.chiamata["model"] == core.MODELLO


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
.venv/Scripts/python -m pytest tests/test_labeling.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.labeling'`.

- [ ] **Step 3: Aggiungi `MODELLO` a `core.py` e la proposta a `budget/labeling.py`**

In `budget/core.py`, tra le costanti: `MODELLO = "claude-sonnet-5"`. È l'unico punto da toccare per cambiare modello; i prompt si cambiano nelle costanti `SYSTEM` dei moduli chiamanti.

Nota sul prompt caching: il system prompt è di circa 300 token, ben sotto la soglia minima cacheabile. Aggiungere `cache_control` pagherebbe il premio di scrittura senza mai produrre una lettura. Non farlo.

```python
"""Proposta di etichetta per i merchant che nessun pattern locale riconosce."""

from __future__ import annotations

import anthropic
from pydantic import BaseModel

from budget import core
from budget.core import MODELLO


class Proposta(BaseModel):
    label: str
    sottocategoria: str | None
    motivazione: str


def _tassonomia_testuale() -> str:
    righe = []
    for label, figli in core.LABELS.items():
        if figli:
            righe.append(
                f"- {label} (sottocategorie opzionali: {', '.join(figli)})"
            )
        else:
            righe.append(f"- {label} (nessuna sottocategoria: usa null)")
    return "\n".join(righe)


SYSTEM = f"""Classifichi transazioni bancarie di un budget personale italiano.

Tassonomia canonica, l'unica ammessa:
{_tassonomia_testuale()}

Regole:
- La sottocategoria e' un raffinamento opzionale: se la label ha sottocategorie
  e una descrive bene la spesa scegline una, altrimenti lascia sottocategoria a
  null (es. un bar generico e' "lifestyle" senza sottocategoria).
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
    if not core.is_valid(proposta.label, proposta.sottocategoria):
        raise ValueError(
            f"Proposta non valida per {impresa!r}: "
            f"({proposta.label!r}, {proposta.sottocategoria!r})"
        )
    return proposta
```

- [ ] **Step 4: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_labeling.py -v
```

Atteso: `5 passed`.

- [ ] **Step 5: Verifica una chiamata reale**

I test usano un client finto: serve un colpo vero per sapere che l'SDK è configurato.

```bash
.venv/Scripts/python -c "
from budget.core import load_settings
from budget.labeling import build_client, propose_label
c = build_client(load_settings().anthropic_api_key)
print(propose_label(c, 'NETFLIX.COM AMSTERDAM'))
print(propose_label(c, 'MCFIT PALESTRA MILANO'))
"
```

Atteso: due proposte coerenti (`subscription svago` / `sport/health` + `palestra`). Se `messages.parse` non esiste, aggiorna l'SDK: `pip install -U anthropic`.

- [ ] **Step 6: Commit**

```bash
git add budget/core.py budget/labeling.py tests/test_labeling.py
git commit -m "feat: proposta di etichetta via API Anthropic con output strutturato"
```

---

### Task 8: Human-in-the-loop a terminale — ✅ COMPLETATO

**Files:**
- Modify: `budget/labeling.py` (aggiungi il loop di conferma)
- Test: aggiungi a `tests/test_labeling.py`

**Interfaces:**
- Consumes: `budget.labeling.Proposta` (Task 7), `budget.labeling.Pattern` (Task 6), `budget.core` (Task 1).
- Produces: `budget.labeling.conferma(impresa: str, proposta: Proposta, input_fn=input, print_fn=print) -> Pattern`.

`input_fn` e `print_fn` sono iniettabili: è ciò che rende il loop testabile senza terminale.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_labeling.py`:

```python
import pytest

from budget.labeling import Proposta
from budget.labeling import conferma
from budget.labeling import Pattern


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
.venv/Scripts/python -m pytest tests/test_labeling.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.labeling'`.

- [ ] **Step 3: Aggiungi il loop di conferma a `budget/labeling.py`**

Il razionale del README: evitare che un'etichetta sbagliata si cristallizzi e si propaghi in silenzio. Solo le regole validate dall'utente entrano nella libreria.

```python
# Conferma umana delle proposte di Claude, a terminale. Solo le regole che
# l'utente approva entrano nella libreria di pattern; il volume di merchant
# nuovi e' basso (pochi al mese), quindi l'interattivita' non pesa.
# Proposta, Pattern e core sono gia' nel modulo: da aggiungere solo Callable.
from collections.abc import Callable


def _chiedi_label(input_fn: Callable[[str], str], print_fn: Callable[..., None]) -> str:
    while True:
        print_fn("Label ammesse: " + ", ".join(core.all_labels()))
        label = input_fn("Label: ").strip()
        if label in core.LABELS:
            return label
        print_fn(f"  '{label}' non e' una label valida. Riprova.")


def _chiedi_sottocategoria(
    label: str, input_fn: Callable[[str], str], print_fn: Callable[..., None]
) -> str | None:
    # La sottocategoria e' opzionale anche per le label con figli: Invio la
    # lascia vuota (es. "bar rossi" -> lifestyle e basta).
    figli = core.LABELS[label]
    if not figli:
        return None
    while True:
        print_fn("Sottocategorie ammesse: " + ", ".join(figli) + "  [Invio = nessuna]")
        sub = input_fn("Sottocategoria: ").strip()
        if not sub:
            return None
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
.venv/Scripts/python -m pytest tests/test_labeling.py -v
```

Atteso: `5 passed`.

- [ ] **Step 5: Commit**

```bash
git add budget/labeling.py tests/test_labeling.py
git commit -m "feat: conferma interattiva delle proposte di etichetta"
```

---

### Task 9: Flusso 1 — script di import — 🔨 IMPLEMENTATO, verifica end-to-end pendente

**Files:**
- Create: `scripts/import_csv.py` — ✅ scritto

**Interfaces:**
- Consumes: `load_settings` (Task 0), `parse_revolut_csv` (Task 3), `connect` + `apply_schema` (Task 4), `insert_transazioni` (Task 5), `load_patterns` + `save_pattern` + `match_pattern` (Task 6), `build_client` + `propose_label` (Task 7), `conferma` (Task 8).
- Produces: nessuna interfaccia per task successive. È un entry point.

Lo script è sottile: nessuna business logic, solo orchestrazione. Ogni pezzo che chiama è già testato.

- [x] **Step 1: Implementa `scripts/import_csv.py`** — import e ramo "nessun CSV" verificati (smoke test non interattivo, senza DB né API).

```python
"""Flusso 1: import CSV Revolut, etichettatura ibrida, caricamento a DB.

Uso:  python scripts/import_csv.py
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from budget.core import load_settings, parse_revolut_csv
from budget.db import apply_schema, connect, insert_transazioni
from budget.labeling import (
    build_client,
    conferma,
    load_patterns,
    match_pattern,
    propose_label,
    save_pattern,
)


def main() -> int:
    settings = load_settings()

    csv_files = sorted(settings.data_dir.glob("*.csv"))
    if not csv_files:
        print(f"Nessun CSV in {settings.data_dir}. Depositane uno e rilancia.")
        return 1

    client = build_client(settings.anthropic_api_key)

    with connect(settings.supabase_dsn) as conn:
        apply_schema(conn, settings.schema_path)
        conn.commit()
        patterns = load_patterns(conn)

        for percorso in csv_files:
            print(f"\n=== {percorso.name} ===")
            transazioni = parse_revolut_csv(percorso)
            print(f"{len(transazioni)} transazioni Card Payment/Card Refund COMPLETED")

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

            processed = settings.data_dir / "processed"
            processed.mkdir(exist_ok=True)
            shutil.move(str(percorso), processed / percorso.name)
            print(f"Spostato in {processed}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Esegui il flusso su un CSV reale**

Deposita un export Revolut in `data/` e lancia:

```bash
.venv/Scripts/python scripts/import_csv.py
```

Atteso: lo script chiede conferma per ogni merchant nuovo, poi stampa `Inserite N, gia' presenti 0` e sposta il CSV in `data/processed/`.

- [ ] **Step 3: Verifica l'idempotenza end-to-end**

Questo è il criterio di successo #2 del README. Verificalo, non darlo per scontato.

```bash
cp data/processed/*.csv data/
.venv/Scripts/python scripts/import_csv.py
```

Atteso: `Inserite 0, gia' presenti N`, e **nessuna** domanda interattiva (tutti i merchant ora hanno un pattern).

- [ ] **Step 4: Commit**

```bash
git add scripts/import_csv.py
git commit -m "feat: script di import ed etichettatura (Flusso 1)"
```

---

### Task 10: Aggregazioni SQL — ✅ COMPLETATO

**Files:**
- Modify: `budget/db.py` (aggiungi le aggregazioni)
- Test: aggiungi a `tests/test_db.py`

**Interfaces:**
- Consumes: `budget.core.ONE_SHOT_SUBCATEGORIES` (Task 1).
- Produces:
  - usa `core.RigaConfronto` (già definita in `core.py`, con la proprietà `scarto`).
  - `confronto_mensile(conn, anno: int, mese: int) -> list[RigaConfronto]` — una riga per ogni label che appare nel budget o nelle spese del mese, ordinate per effettivo decrescente.
  - `storico_per_label(conn, anno: int, mese: int, n_mesi: int, escludi_one_shot: bool) -> list[dict]` — righe `{"anno", "mese", "label", "speso"}` per gli `n_mesi` **precedenti** a (anno, mese).

Tutte le somme sono `GROUP BY` in SQL: Python riceve risultati già compatti, come richiesto dal README §4.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_db.py`:

```python
from datetime import datetime
from decimal import Decimal

import pytest

from budget.db import confronto_mensile, storico_per_label
from budget.db import save_budget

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
.venv/Scripts/python -m pytest tests/test_db.py -v
```

Atteso: FAIL con `ModuleNotFoundError: No module named 'budget.db'`.

- [ ] **Step 3: Aggiungi le aggregazioni a `budget/db.py`**

`FULL OUTER JOIN` perché una label può avere budget senza spese (le tasse previste ma non ancora pagate) o spese senza budget (una categoria nuova).

```python
# In coda a budget/db.py — estrazioni e totali: tutto in SQL, lato DB.
# psycopg e core sono gia' importati; da aggiungere solo RigaConfronto.
from budget.core import RigaConfronto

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
                "one_shot": list(core.ONE_SHOT_SUBCATEGORIES),
            },
        )
        return cur.fetchall()
```

- [ ] **Step 4: Esegui il test e verifica che passi**

```bash
.venv/Scripts/python -m pytest tests/test_db.py -v
```

Atteso: `7 passed`.

- [ ] **Step 5: Commit**

```bash
git add budget/db.py tests/test_db.py
git commit -m "feat: aggregazioni mensili e storico per label in SQL"
```

---

### Task 11: Forecast con media ponderata — ✅ COMPLETATO

**Files:**
- Create: `budget/forecast.py`
- Test: `tests/test_forecast.py`

**Interfaces:**
- Consumes: `budget.core.SUBSCRIPTION_LABELS`, `MANUAL_ONLY_LABELS` (Task 1); l'output di `storico_per_label` (Task 10).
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

- [ ] **Step 3: Implementa `budget/forecast.py`**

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

from budget import core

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
        if label in core.MANUAL_ONLY_LABELS:
            # Il codice non puo' prevederle: l'utente le inserisce nel passo interattivo.
            forecast[label] = Decimal("0.00")
        elif label in core.SUBSCRIPTION_LABELS:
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
git add budget/forecast.py tests/test_forecast.py
git commit -m "feat: forecast con media ponderata, subscription invariate, tasse manuali"
```

---

### Task 12: Rendering HTML e grafici — ✅ COMPLETATO

**Files:**
- Create: `budget/render.py`, `budget/templates/dashboard.html.j2`
- Test: `tests/test_render.py`

**Interfaces:**
- Consumes: `core.RigaConfronto` (da `budget.core`).
- Produces: `budget.render.render_dashboard(righe: Sequence[RigaConfronto], anno: int, mese: int, sintesi: str, output_dir: Path) -> Path`.

**Scelte di visualizzazione.** Il confronto previsto-vs-effettivo per label è un confronto di *magnitudine* tra due serie sulle stesse categorie: barre raggruppate, un solo asse Y (mai due scale). Due serie → legenda sempre presente, quindi l'identità non è mai affidata al solo colore. Slot categorici 1 e 2 della palette validata: blu `#2a78d6` (previsto) e aqua `#1baf7a` (effettivo). L'aqua sta sotto 3:1 di contrasto sulla superficie chiara, quindi si applica la *relief rule*: la dashboard include sempre la tabella dei valori sotto il grafico. Estremi delle barre arrotondati a 4px ancorati alla baseline, griglia recessiva, tooltip su hover.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_render.py`:

```python
import json
import re
from decimal import Decimal

from budget.core import RigaConfronto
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

- [ ] **Step 3: Scrivi `budget/templates/dashboard.html.j2`**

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

- [ ] **Step 4: Implementa `budget/render.py`**

```python
"""Rendering della dashboard HTML."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from budget.core import RigaConfronto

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
from budget.core import RigaConfronto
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
git add budget/render.py budget/templates tests/test_render.py
git commit -m "feat: dashboard HTML con grafico a barre raggruppate e tabella dei valori"
```

---

### Task 13: Sintesi narrativa — ✅ COMPLETATO

**Files:**
- Create: `budget/narrative.py`
- Test: `tests/test_narrative.py`

**Interfaces:**
- Consumes: `core.RigaConfronto` (da `budget.core`) e l'output di `storico_per_label` (Task 10).
- Produces: `budget.narrative.genera_sintesi(client, righe: Sequence[RigaConfronto], storico: list[dict], anno: int, mese: int) -> str`.

Il README §9 è esplicito: commento **descrittivo, non prescrittivo**. Niente consigli, niente alert. Il modello riceve anche i totali storici per label, così può cogliere i trend («cene in aumento per il terzo mese di fila») e non solo la fotografia del mese.

- [ ] **Step 1: Scrivi il test che fallisce**

`tests/test_narrative.py`:

```python
from decimal import Decimal
from types import SimpleNamespace

from budget import core
from budget.core import RigaConfronto
from budget.narrative import genera_sintesi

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


def test_usa_il_modello_condiviso():
    client = FakeClient()
    genera_sintesi(client, RIGHE, STORICO, 2026, 7)
    assert client.messages.chiamata["model"] == core.MODELLO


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

- [ ] **Step 3: Implementa `budget/narrative.py`**

`thinking` adattivo con `effort: "medium"`: è un compito di scrittura, non una classificazione. I blocchi `thinking` arrivano con testo vuoto (default `display: "omitted"`), quindi vanno filtrati per tipo prima di leggere il testo.

```python
"""Flusso 4: sintesi narrativa del mese, prodotta da Claude."""

from __future__ import annotations

from collections.abc import Sequence

import anthropic

from budget.core import MODELLO, RigaConfronto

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
git add budget/narrative.py tests/test_narrative.py
git commit -m "feat: sintesi narrativa descrittiva del mese"
```

---

### Task 14: Flusso 2+4 — script di analisi mensile — ✅ COMPLETATO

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

from budget.core import load_settings
from budget.db import connect
from budget.labeling import build_client
from budget.narrative import genera_sintesi
from budget.db import confronto_mensile, storico_per_label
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

### Task 15: Flusso 3 — script di generazione budget — 🔨 IMPLEMENTATO, ciclo interattivo da eseguire

**Files:**
- Create: `scripts/generate_budget.py`, `budget/templates/budget.html.j2`
- Modify: `budget/render.py` (aggiungi `render_budget`)
- Test: `tests/test_render.py` (aggiungi i test di `render_budget`)

**Interfaces:**
- Consumes: `storico_per_label` (Task 10), `genera_forecast` (Task 11), `save_budget` (Task 5), la tassonomia di `core` (Task 1).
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

- [ ] **Step 3: Scrivi `budget/templates/budget.html.j2`**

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

- [ ] **Step 4: Aggiungi `render_budget` a `budget/render.py`**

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

from budget import core
from budget.core import load_settings
from budget.db import connect
from budget.forecast import genera_forecast
from budget.db import storico_per_label
from budget.render import render_budget
from budget.db import save_budget


def _periodo(argv: list[str]) -> tuple[int, int]:
    if len(argv) == 3:
        return int(argv[1]), int(argv[2])
    oggi = date.today()
    return oggi.year, oggi.month


def _rivedi(voci: dict[str, Decimal]) -> dict[str, Decimal]:
    """Human-in-the-loop: spese preventivate che il codice non puo' prevedere."""
    print("\nProposta del forecast:")
    for label in core.all_labels():
        proposto = voci.get(label, Decimal("0.00"))
        nota = "  <- da inserire a mano" if label in core.MANUAL_ONLY_LABELS else ""
        print(f"  {label:<26} {proposto:>10}{nota}")

    print("\nInvio per accettare, oppure digita il nuovo importo.")
    riviste: dict[str, Decimal] = {}
    for label in core.all_labels():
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
git add scripts/generate_budget.py budget/render.py budget/templates/budget.html.j2 tests/test_render.py
git commit -m "feat: script di generazione budget con revisione interattiva (Flusso 3)"
```

---

## Copertura del README

| Sezione | Dove è implementata |
|---|---|
| §4 Architettura a tre livelli | SQL in `db.py`, Python in `forecast.py`, HTML in `render.py` |
| §5 Schema dati | `schema.sql`; `analisi_mesi` fuori scope per decisione esplicita |
| §5 Idempotenza | `row_fingerprint`/`assign_ids` in `core.py` + `ON CONFLICT DO NOTHING` in `db.py` |
| §5 Tassonomia in un punto unico | `core.LABELS` + `tests/test_db.py` |
| §6 Flusso 1 | Task 3, 6, 7, 8, 9 |
| §7 Flusso 2 | Task 10, 12, 14 |
| §8 Flusso 3 | Task 11, 15 |
| §9 Flusso 4 | Task 13, 14 |
| §10 Secondo parser | `core.Transazione` è il contratto; un nuovo parser è una nuova funzione accanto a `parse_revolut_csv` |
| §10 Flag `one_shot` per transazione | Evoluzione: colonna booleana su `transazioni`, override di `ONE_SHOT_SUBCATEGORIES` |
| §11 Segreti | `load_settings` in `core.py`, `.gitignore` |
| §12 Criteri di successo | #1 Task 15 Step 7 · #2 Task 9 Step 3 · #3 Task 6 · #4 `PESI` in `forecast.py` |

## Decisioni prese in fase di pianificazione

Queste sono scelte mie, non del README. Se una non convince, è il punto giusto dove intervenire.

1. **`analisi_mesi` non esiste.** Le transazioni sono la fonte di verità e il confronto è una query da millisecondi. Aggiungerla creerebbe una seconda fonte di verità da tenere coerente.
2. **La libreria di pattern vive a DB, non in un JSON.** È dato mutabile scritto dal flusso interattivo: in un file tracciato da git, ogni import sporcherebbe il working tree.
3. **`tasse` è proposta a zero dal forecast.** Il README dice che le tasse rientrano nel passo interattivo, non nella media. Ho reso la regola esplicita con `MANUAL_ONLY_LABELS` invece di lasciarla implicita.
4. **I test che toccano il DB usano Supabase reale con rollback.** Alternativa scartata: testcontainers, che richiede Docker su Windows per un progetto personale. Costo: i test `db` si saltano senza connessione.
5. **Il budget HTML è una tabella, non un grafico.** Un budget è una lista di importi preventivati; non c'è confronto da mostrare finché il mese non è chiuso.
6. **Niente migrazioni: `schema.sql` unico e riallineante.** Un solo ambiente e un solo utente: il versionamento delle migrazioni non avrebbe consumatori. I CHECK vengono droppati e ricreati a ogni esecuzione dello schema, quindi riapplicarlo riallinea sempre il DB alla tassonomia senza toccare le righe.
