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
    conferma,
    load_patterns,
    match_pattern,
    propose_label,
    save_pattern,
)

NETFLIX = Pattern("netflix", "subscription svago", None)
ZALANDO = Pattern("zalando", "acquisti", None)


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
    # "cene" non e' una sottocategoria di acquisti.
    with pytest.raises(ValueError, match="non valida"):
        Pattern("x", "acquisti", "cene").valida()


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
        save_pattern(conn, Pattern("x", "acquisti", "cene"))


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
    client = FakeClient(Proposta(label="acquisti", sottocategoria=None, motivazione="x"))
    assert propose_label(client, "ZALANDO SE").label == "acquisti"


def test_usa_il_modello_condiviso():
    client = FakeClient(Proposta(label="acquisti", sottocategoria=None, motivazione="x"))
    propose_label(client, "ZALANDO SE")
    assert client.messages.chiamata["model"] == core.MODELLO


def test_il_prompt_contiene_la_tassonomia_e_il_merchant():
    client = FakeClient(Proposta(label="acquisti", sottocategoria=None, motivazione="x"))
    propose_label(client, "ZALANDO SE")
    system = client.messages.chiamata["system"]
    assert "lifestyle" in system and "colazioni" in system
    assert "ZALANDO SE" in client.messages.chiamata["messages"][0]["content"]


def test_non_passa_parametri_di_sampling():
    client = FakeClient(Proposta(label="acquisti", sottocategoria=None, motivazione="x"))
    propose_label(client, "ZALANDO SE")
    vietati = {"temperature", "top_p", "top_k"}
    assert vietati.isdisjoint(client.messages.chiamata)


def test_una_proposta_con_sottocategoria_su_label_senza_figli_solleva():
    # "tasse" non ha figli: una sottocategoria rende la coppia invalida.
    client = FakeClient(Proposta(label="tasse", sottocategoria="cene", motivazione="x"))
    with pytest.raises(ValueError, match="non valida"):
        propose_label(client, "AGENZIA ENTRATE")


def test_una_proposta_lifestyle_senza_sottocategoria_e_valida():
    # Coerente con l'invariante: lifestyle da sola e' accettata.
    client = FakeClient(Proposta(label="lifestyle", sottocategoria=None, motivazione="x"))
    assert propose_label(client, "BAR ROSSI").sottocategoria is None


# --------------- conferma umana a terminale (Task 8) ---------------


def _risposte(*valori):
    iteratore = iter(valori)
    return lambda _prompt="": next(iteratore)


def test_invio_accetta_la_proposta():
    proposta = Proposta(label="acquisti", sottocategoria=None, motivazione="e-commerce")
    risultato = conferma(
        "ZALANDO SE", proposta, input_fn=_risposte("", "zalando"), print_fn=lambda *_: None
    )
    assert risultato == Pattern("zalando", "acquisti", None)


def test_puo_correggere_la_label_e_scegliere_la_sottocategoria():
    proposta = Proposta(label="acquisti", sottocategoria=None, motivazione="e-commerce")
    risultato = conferma(
        "IBS.IT",
        proposta,
        input_fn=_risposte("n", "acquisti", "libri", "ibs.it"),
        print_fn=lambda *_: None,
    )
    assert risultato == Pattern("ibs.it", "acquisti", "libri")


def test_chiede_la_sottocategoria_per_le_label_con_figli():
    proposta = Proposta(label="acquisti", sottocategoria=None, motivazione="x")
    risultato = conferma(
        "MCFIT",
        proposta,
        input_fn=_risposte("n", "sport/health", "palestra", "mcfit"),
        print_fn=lambda *_: None,
    )
    assert risultato == Pattern("mcfit", "sport/health", "palestra")


def test_puo_lasciare_vuota_la_sottocategoria_su_label_con_figli():
    # Ramo nuovo: Invio alla sottocategoria di lifestyle -> nessuna.
    proposta = Proposta(label="acquisti", sottocategoria=None, motivazione="x")
    risultato = conferma(
        "BAR ROSSI",
        proposta,
        input_fn=_risposte("n", "lifestyle", "", "bar rossi"),
        print_fn=lambda *_: None,
    )
    assert risultato == Pattern("bar rossi", "lifestyle", None)


def test_ripete_finche_la_label_non_e_valida():
    proposta = Proposta(label="acquisti", sottocategoria=None, motivazione="x")
    risultato = conferma(
        "X",
        proposta,
        input_fn=_risposte("n", "criptovalute", "tasse", "x"),
        print_fn=lambda *_: None,
    )
    assert risultato.label == "tasse"


def test_ripete_finche_la_sottocategoria_non_e_valida():
    proposta = Proposta(label="acquisti", sottocategoria=None, motivazione="x")
    risultato = conferma(
        "MCFIT",
        proposta,
        input_fn=_risposte("n", "sport/health", "aperitivi", "palestra", "mcfit"),
        print_fn=lambda *_: None,
    )
    assert risultato == Pattern("mcfit", "sport/health", "palestra")


def test_il_pattern_vuoto_ricade_sul_merchant_intero():
    proposta = Proposta(label="acquisti", sottocategoria=None, motivazione="x")
    risultato = conferma(
        "ZALANDO SE", proposta, input_fn=_risposte("", ""), print_fn=lambda *_: None
    )
    assert risultato.pattern == "zalando se"


def test_rifiuta_un_pattern_che_non_e_sottostringa_del_merchant():
    # Guardrail: 'hbomax' non compare in 'Max', quindi non aggancerebbe mai
    # questo merchant. Va rifiutato e richiesto finche' non e' una sottostringa.
    proposta = Proposta(label="subscription svago", sottocategoria=None, motivazione="x")
    risultato = conferma(
        "Max",
        proposta,
        input_fn=_risposte("", "hbomax", "max"),
        print_fn=lambda *_: None,
    )
    assert risultato == Pattern("max", "subscription svago", None)
