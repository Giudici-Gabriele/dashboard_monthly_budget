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


# ----------------------- scritture (Task 5) ------------------------


def _tx(id_tx="abc", label="acquisti", sottocategoria=None):
    return core.Transazione(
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
    from budget.db import insert_transazioni

    assert insert_transazioni(conn, [_tx("a"), _tx("b")]) == 2


def test_reinserire_le_stesse_righe_non_crea_duplicati(conn):
    from budget.db import insert_transazioni

    insert_transazioni(conn, [_tx("a")])
    assert insert_transazioni(conn, [_tx("a")]) == 0
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) AS n FROM transazioni WHERE id_transazione = 'a'")
        assert cur.fetchone()["n"] == 1


def test_rifiuta_una_transazione_senza_label(conn):
    from budget.db import insert_transazioni

    with pytest.raises(ValueError, match="senza label"):
        insert_transazioni(conn, [_tx("a", label=None)])


def test_rifiuta_una_coppia_label_sottocategoria_incoerente(conn):
    from budget.db import insert_transazioni

    with pytest.raises(ValueError, match="non valida"):
        insert_transazioni(conn, [_tx("a", label="acquisti", sottocategoria="cene")])


def test_una_transazione_invalida_non_inserisce_le_altre(conn):
    # La validazione precede ogni scrittura: se una riga del batch e' invalida,
    # nessuna riga del batch entra a DB.
    from budget.db import insert_transazioni

    with pytest.raises(ValueError):
        insert_transazioni(conn, [_tx("buona"), _tx("cattiva", label=None)])
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) AS n FROM transazioni WHERE id_transazione = 'buona'")
        assert cur.fetchone()["n"] == 0


def test_insert_di_lista_vuota_ritorna_zero(conn):
    from budget.db import insert_transazioni

    assert insert_transazioni(conn, []) == 0


def test_save_budget_sovrascrive_il_mese(conn):
    from budget.db import save_budget

    save_budget(conn, 2026, 7, {"acquisti": Decimal("100.00")})
    save_budget(conn, 2026, 7, {"acquisti": Decimal("150.00")})
    with conn.cursor() as cur:
        cur.execute(
            "SELECT importo FROM budget WHERE anno=2026 AND mese=7 AND label='acquisti'"
        )
        assert cur.fetchone()["importo"] == Decimal("150.00")


# ----------------------- aggregazioni SQL (Task 10) ------------------------


@pytest.fixture
def conn_vuoto(conn):
    """Come `conn`, ma parte da transazioni/budget vuote: le aggregazioni
    lavorano su un DB pulito senza vedere i dati reali gia' importati. Il
    DELETE vive nella transazione del test e il rollback di `conn` lo annulla,
    quindi le righe vere restano intatte."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM transazioni")
        cur.execute("DELETE FROM budget")
    return conn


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


def test_confronto_somma_le_spese_del_mese(conn_vuoto):
    from budget.db import confronto_mensile, save_budget

    _spesa(conn_vuoto, "a", datetime(2026, 7, 5), "-30.00", "acquisti")
    _spesa(conn_vuoto, "b", datetime(2026, 7, 20), "-20.00", "acquisti")
    save_budget(conn_vuoto, 2026, 7, {"acquisti": Decimal("60.00")})

    righe = confronto_mensile(conn_vuoto, 2026, 7)
    assert righe == [
        core.RigaConfronto(
            label="acquisti", previsto=Decimal("60.00"), effettivo=Decimal("50.00")
        )
    ]


def test_il_rimborso_abbassa_il_totale(conn_vuoto):
    from budget.db import confronto_mensile

    _spesa(conn_vuoto, "a", datetime(2026, 7, 5), "-30.00", "acquisti")
    _spesa(conn_vuoto, "b", datetime(2026, 7, 6), "10.00", "acquisti")  # reso
    righe = confronto_mensile(conn_vuoto, 2026, 7)
    assert righe[0].effettivo == Decimal("20.00")


def test_esclude_i_mesi_adiacenti(conn_vuoto):
    from budget.db import confronto_mensile

    _spesa(conn_vuoto, "a", datetime(2026, 6, 30, 23, 59), "-99.00", "acquisti")
    _spesa(conn_vuoto, "b", datetime(2026, 8, 1, 0, 0), "-99.00", "acquisti")
    _spesa(conn_vuoto, "c", datetime(2026, 7, 15), "-10.00", "acquisti")
    righe = confronto_mensile(conn_vuoto, 2026, 7)
    assert righe[0].effettivo == Decimal("10.00")


def test_una_label_a_budget_senza_spese_compare_con_effettivo_zero(conn_vuoto):
    from budget.db import confronto_mensile, save_budget

    save_budget(conn_vuoto, 2026, 7, {"tasse": Decimal("400.00")})
    righe = confronto_mensile(conn_vuoto, 2026, 7)
    tasse = next(r for r in righe if r.label == "tasse")
    assert tasse.previsto == Decimal("400.00")
    assert tasse.effettivo == Decimal("0")


def test_una_spesa_senza_budget_compare_con_previsto_zero(conn_vuoto):
    from budget.db import confronto_mensile

    _spesa(conn_vuoto, "a", datetime(2026, 7, 5), "-30.00", "acquisti")
    righe = confronto_mensile(conn_vuoto, 2026, 7)
    assert righe[0].previsto == Decimal("0")


def test_storico_prende_i_mesi_precedenti_non_quello_corrente(conn_vuoto):
    from budget.db import storico_per_label

    _spesa(conn_vuoto, "a", datetime(2026, 6, 5), "-10.00", "acquisti")
    _spesa(conn_vuoto, "b", datetime(2026, 7, 5), "-99.00", "acquisti")
    righe = storico_per_label(conn_vuoto, 2026, 7, n_mesi=4, escludi_one_shot=False)
    assert {(r["anno"], r["mese"]) for r in righe} == {(2026, 6)}


def test_storico_puo_escludere_le_sottocategorie_one_shot(conn_vuoto):
    from budget.db import storico_per_label

    _spesa(conn_vuoto, "a", datetime(2026, 6, 5), "-1200.00", "lifestyle", "vacanze")
    _spesa(conn_vuoto, "b", datetime(2026, 6, 6), "-40.00", "lifestyle", "cene")
    righe = storico_per_label(conn_vuoto, 2026, 7, n_mesi=4, escludi_one_shot=True)
    assert righe[0]["speso"] == Decimal("40.00")


# --------------------------- incasso mensile (v2) --------------------------


def test_get_incasso_assente_ritorna_none(conn):
    from budget.db import get_incasso

    assert get_incasso(conn, 2099, 1) is None


def test_save_e_get_incasso_roundtrip(conn):
    from budget.db import get_incasso, save_incasso

    save_incasso(conn, 2099, 1, Decimal("1500.00"))
    assert get_incasso(conn, 2099, 1) == Decimal("1500.00")


def test_save_incasso_sovrascrive_il_mese(conn):
    from budget.db import get_incasso, save_incasso

    save_incasso(conn, 2099, 1, Decimal("1500.00"))
    save_incasso(conn, 2099, 1, Decimal("1600.00"))
    assert get_incasso(conn, 2099, 1) == Decimal("1600.00")
