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
from budget.core import Transazione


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
