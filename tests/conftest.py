"""Fixture per i test marcati `db`.

Il DB e' il Supabase vero, non un'istanza usa e getta: ogni test gira in una
transazione e fa rollback, cosi' nessun test lascia righe. Lo schema viene
applicato (e committato) una volta per sessione: e' l'unico effetto persistente.
"""

import os
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def _dsn():
    dsn = os.environ.get("SUPABASE_DIRECT_CONNECTION")
    if not dsn:
        from dotenv import load_dotenv

        load_dotenv(_ROOT / ".env", override=False)
        dsn = os.environ.get("SUPABASE_DIRECT_CONNECTION")
    if not dsn:
        pytest.skip("SUPABASE_DIRECT_CONNECTION non configurata")
    return dsn


@pytest.fixture(scope="session")
def _schema_pronto(_dsn):
    from budget.db import apply_schema, connect

    conn = connect(_dsn)
    try:
        apply_schema(conn, _ROOT / "schema.sql")
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def conn(_dsn, _schema_pronto):
    """Connessione con rollback automatico: nessun test lascia righe a DB."""
    from budget.db import connect

    connessione = connect(_dsn)
    try:
        yield connessione
    finally:
        connessione.rollback()
        connessione.close()
