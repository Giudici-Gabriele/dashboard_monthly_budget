"""Etichettatura ibrida: pattern locali, proposta Claude, conferma umana.

I test di matching sono puri; quelli di persistenza (marcati `db`) fanno
roundtrip sul Postgres reale con rollback.
"""

from types import SimpleNamespace

import pytest

from budget import core
from budget.labeling import (
    Pattern,
    Proposta,
    load_patterns,
    match_pattern,
    propose_label,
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


# ------------------ proposta via API Anthropic (Task 7) ------------------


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


def test_una_proposta_con_sottocategoria_su_label_senza_figli_solleva():
    client = FakeClient(Proposta(label="shopping", sottocategoria="cene", motivazione="x"))
    with pytest.raises(ValueError, match="non valida"):
        propose_label(client, "ZALANDO SE")


def test_una_proposta_lifestyle_senza_sottocategoria_e_valida():
    # Coerente con l'invariante nuova: lifestyle da sola e' accettata.
    client = FakeClient(Proposta(label="lifestyle", sottocategoria=None, motivazione="x"))
    assert propose_label(client, "BAR ROSSI").sottocategoria is None
