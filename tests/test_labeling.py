"""Etichettatura ibrida: pattern locali, proposta Claude, conferma umana.

I test di matching sono puri; quelli di persistenza (marcati `db`) fanno
roundtrip sul Postgres reale con rollback.
"""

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
    # "bar rossi" entra come lifestyle e basta: la sottocategoria e' opzionale,
    # e la regola specifica sovrascrive la generica "bar".
    generico = Pattern("bar", "lifestyle", "colazioni")
    specifico = Pattern("bar rossi", "lifestyle", None)
    assert match_pattern("BAR ROSSI MILANO", [generico, specifico]) == specifico


def test_lista_di_pattern_vuota_non_matcha():
    assert match_pattern("QUALSIASI COSA", []) is None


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


@pytest.mark.db
def test_save_pattern_normalizza_la_chiave_in_minuscolo(conn):
    # Il pattern e' salvato in minuscolo perche' match_pattern confronta in
    # minuscolo: salvarlo maiuscolo lo renderebbe irraggiungibile.
    save_pattern(conn, Pattern("NETFLIX", "subscription svago", None))
    trovati = [p for p in load_patterns(conn) if p.pattern == "netflix"]
    assert len(trovati) == 1


@pytest.mark.db
def test_save_pattern_rifiuta_una_coppia_invalida(conn):
    with pytest.raises(ValueError, match="non valida"):
        save_pattern(conn, Pattern("x", "shopping", "cene"))
