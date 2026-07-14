"""Accesso a Postgres: connessione e applicazione dello schema.

Connessione diretta (non client REST) perche' le aggregazioni devono restare
eseguite lato DB, in SQL vero. Non esistono migrazioni: schema.sql e'
riallineante (i CHECK vengono droppati e ricreati a ogni esecuzione), quindi
apply_schema si puo' rilanciare in qualunque momento.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from budget import core
from budget.core import RigaConfronto, Transazione


def connect(dsn: str) -> psycopg.Connection:
    return psycopg.connect(dsn, row_factory=dict_row)


def apply_schema(conn: psycopg.Connection, schema_path: Path) -> None:
    """Applica schema.sql. Il commit resta al chiamante: i test lo eseguono
    dentro una transazione con rollback senza toccare il DB condiviso."""
    with conn.cursor() as cur:
        cur.execute(Path(schema_path).read_text(encoding="utf-8"))


def insert_transazioni(
    conn: psycopg.Connection, transazioni: Sequence[Transazione]
) -> int:
    """Inserisce le transazioni, ritorna quante ne sono entrate davvero.

    La validazione precede ogni scrittura: se una riga del batch e' invalida
    l'intero batch si ferma prima di toccare il DB. ON CONFLICT DO NOTHING
    rende l'idempotenza una proprieta' garantita dal DB (criterio #2 del
    README), non una speranza: reimportare lo stesso CSV non crea duplicati.
    """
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
        # psycopg >= 3.2: executemany popola rowcount con la somma delle righe
        # affette, quindi qui e' il numero di righe non duplicate.
        return cur.rowcount


def save_budget(
    conn: psycopg.Connection, anno: int, mese: int, voci: Mapping[str, Decimal]
) -> None:
    """Salva il budget del mese, sovrascrivendo le voci gia' presenti."""
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO budget (anno, mese, label, importo)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (anno, mese, label) DO UPDATE SET importo = EXCLUDED.importo
            """,
            [(anno, mese, label, importo) for label, importo in voci.items()],
        )


def save_incasso(
    conn: psycopg.Connection, anno: int, mese: int, importo: Decimal
) -> None:
    """Salva l'incasso del mese (upsert): alimenta il KPI incassato - speso."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO incasso (anno, mese, importo)
            VALUES (%s, %s, %s)
            ON CONFLICT (anno, mese) DO UPDATE SET importo = EXCLUDED.importo
            """,
            (anno, mese, importo),
        )


def get_incasso(
    conn: psycopg.Connection, anno: int, mese: int
) -> Decimal | None:
    """Incasso del mese, o None se non ancora inserito."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT importo FROM incasso WHERE anno = %s AND mese = %s", (anno, mese)
        )
        riga = cur.fetchone()
    return riga["importo"] if riga else None


# ----------------- estrazioni e totali: tutto in SQL, lato DB ----------------
#
# Il DB restituisce risultati gia' compatti (una riga per label/mese); Python
# applica solo pesi e confronti a valle. FULL OUTER JOIN nel confronto perche'
# una label puo' avere budget senza spese (tasse previste ma non pagate) o
# spese senza budget (categoria nuova).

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
  AND (NOT %(escludi)s OR sottocategoria IS NULL
       OR NOT (sottocategoria = ANY(%(one_shot)s)))
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3
"""


def confronto_mensile(
    conn: psycopg.Connection, anno: int, mese: int
) -> list[RigaConfronto]:
    """Previsto vs effettivo per ogni label che compare a budget o nelle spese
    del mese, ordinate per effettivo decrescente."""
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
    """Speso per label negli `n_mesi` precedenti a (anno, mese), quello corrente
    escluso. Con escludi_one_shot le sottocategorie non ricorrenti sono tolte a
    monte, cosi' non inquinano la media del forecast."""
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
