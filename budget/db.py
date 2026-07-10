"""Accesso a Postgres: connessione e applicazione dello schema.

Connessione diretta (non client REST) perche' le aggregazioni devono restare
eseguite lato DB, in SQL vero. Non esistono migrazioni: schema.sql e'
riallineante (i CHECK vengono droppati e ricreati a ogni esecuzione), quindi
apply_schema si puo' rilanciare in qualunque momento.
"""

from __future__ import annotations

from pathlib import Path

import psycopg
from psycopg.rows import dict_row


def connect(dsn: str) -> psycopg.Connection:
    return psycopg.connect(dsn, row_factory=dict_row)


def apply_schema(conn: psycopg.Connection, schema_path: Path) -> None:
    """Applica schema.sql. Il commit resta al chiamante: i test lo eseguono
    dentro una transazione con rollback senza toccare il DB condiviso."""
    with conn.cursor() as cur:
        cur.execute(Path(schema_path).read_text(encoding="utf-8"))
