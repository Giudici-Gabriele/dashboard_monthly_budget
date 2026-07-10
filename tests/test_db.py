"""Allineamento tra core.LABELS e i CHECK di schema.sql.

Le liste di label sono replicate in tre tabelle: questi test falliscono se una
label aggiunta a core.py non arriva in tutte le liste di schema.sql. La verifica
copre anche la proprieta' che regge il file unico: riapplicare lo schema deve
ricreare i CHECK, non saltarli perche' le tabelle esistono gia'.
"""

from datetime import datetime
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from budget import core

pytestmark = pytest.mark.db

_SCHEMA = Path(__file__).resolve().parents[1] / "schema.sql"


def _inserisci_transazione(conn, label, sottocategoria, id_tx):
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO transazioni (id_transazione, conto_di_esecuzione,
                data_esecuzione, importo, impresa, valuta, label, sottocategoria)
            VALUES (%s, 'Current', %s, %s, 'TEST', 'EUR', %s, %s)
            """,
            (id_tx, datetime(2026, 1, 1), Decimal("-1.00"), label, sottocategoria),
        )


def _inserisci_budget(conn, label):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO budget (anno, mese, label, importo) VALUES (2026, 1, %s, %s)",
            (label, Decimal("10.00")),
        )


def _inserisci_pattern(conn, label, pattern):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO merchant_pattern (pattern, label) VALUES (%s, %s)",
            (pattern, label),
        )


# --------------------------- transazioni ---------------------------


def test_transazioni_accetta_ogni_label_della_tassonomia(conn):
    for i, label in enumerate(core.all_labels()):
        sub = core.LABELS[label][0] if core.LABELS[label] else None
        _inserisci_transazione(conn, label, sub, id_tx=f"label-{i}")


def test_transazioni_accetta_ogni_sottocategoria_della_tassonomia(conn):
    for i, sub in enumerate(core.all_sottocategorie()):
        label = next(l for l, figli in core.LABELS.items() if sub in figli)
        _inserisci_transazione(conn, label, sub, id_tx=f"sub-{i}")


def test_transazioni_rifiuta_una_label_inventata(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        _inserisci_transazione(conn, "criptovalute", None, id_tx="x")


def test_transazioni_rifiuta_una_sottocategoria_inventata(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        _inserisci_transazione(conn, "lifestyle", "aperitivi", id_tx="x")


# ----------------------------- budget ------------------------------


def test_budget_accetta_ogni_label_della_tassonomia(conn):
    for label in core.all_labels():
        _inserisci_budget(conn, label)


def test_budget_rifiuta_una_label_inventata(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        _inserisci_budget(conn, "criptovalute")


# ------------------------- merchant_pattern ------------------------


def test_merchant_pattern_accetta_ogni_label_della_tassonomia(conn):
    for i, label in enumerate(core.all_labels()):
        _inserisci_pattern(conn, label, pattern=f"pattern-{i}")


def test_merchant_pattern_rifiuta_una_label_inventata(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        _inserisci_pattern(conn, "criptovalute", pattern="x")


# -------------------- proprieta' dello schema unico -----------------


def test_riapplicare_lo_schema_non_solleva(conn):
    from budget.db import apply_schema

    apply_schema(conn, _SCHEMA)


def test_riapplicare_lo_schema_ricrea_i_check_sulle_tabelle_esistenti(conn):
    # E' la proprieta' che sostituisce le migrazioni: se i CHECK non venissero
    # droppati e ricreati, una label aggiunta a schema.sql non arriverebbe mai
    # a un DB gia' inizializzato.
    from budget.db import apply_schema

    with conn.cursor() as cur:
        cur.execute("ALTER TABLE transazioni DROP CONSTRAINT label_valida")

    apply_schema(conn, _SCHEMA)

    with pytest.raises(psycopg.errors.CheckViolation):
        _inserisci_transazione(conn, "criptovalute", None, id_tx="x")
