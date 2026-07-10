from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from budget import core
from budget.core import (
    Pattern,
    RigaConfronto,
    assign_ids,
    load_settings,
    parse_revolut_csv,
    row_fingerprint,
)


# --- configurazione -----------------------------------------------------

def test_load_settings_legge_le_variabili(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("SUPABASE_DIRECT_CONNECTION", "postgresql://u:p@h:5432/db")
    monkeypatch.setenv("BUDGET_ROOT", str(tmp_path))

    settings = load_settings()

    assert settings.anthropic_api_key == "sk-ant-test"
    assert settings.data_dir == tmp_path / "data"
    assert settings.data_dir.is_dir()
    assert settings.schema_path == tmp_path / "schema.sql"


def test_load_settings_senza_api_key_solleva(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("SUPABASE_DIRECT_CONNECTION", "postgresql://u:p@h:5432/db")
    monkeypatch.setenv("BUDGET_ROOT", str(tmp_path))

    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        load_settings()


# --- tassonomia ---------------------------------------------------------

def test_lifestyle_ha_le_sue_sottocategorie():
    assert core.LABELS["lifestyle"] == ("cene", "colazioni", "vacanze", "eventi")


def test_acquisti_ha_le_sue_sottocategorie():
    assert core.LABELS["acquisti"] == ("libri", "shopping", "altro")


def test_shopping_e_libri_studio_non_sono_piu_label():
    assert "shopping" not in core.LABELS
    assert "libri/studio" not in core.LABELS


def test_label_senza_figli_accetta_solo_none():
    assert core.is_valid("tasse", None) is True
    assert core.is_valid("tasse", "cene") is False


def test_label_con_figli_accetta_una_sottocategoria_valida_o_nessuna():
    # La sottocategoria e' un raffinamento opzionale: "bar rossi" puo' entrare
    # come lifestyle e basta, senza scegliere cene o colazioni.
    assert core.is_valid("lifestyle", "cene") is True
    assert core.is_valid("lifestyle", None) is True
    assert core.is_valid("lifestyle", "palestra") is False


def test_label_inventata_non_e_valida():
    assert core.is_valid("criptovalute", None) is False


def test_gli_insiemi_speciali_sono_sottoinsiemi_della_tassonomia():
    assert core.ONE_SHOT_SUBCATEGORIES <= set(core.all_sottocategorie())
    assert core.SUBSCRIPTION_LABELS <= set(core.all_labels())
    assert core.MANUAL_ONLY_LABELS <= set(core.all_labels())


# --- dataclass di dominio -----------------------------------------------

def test_pattern_con_coppia_invalida_e_rifiutato():
    with pytest.raises(ValueError, match="non valida"):
        Pattern("x", "acquisti", "cene").valida()


def test_riga_confronto_calcola_lo_scarto():
    riga = RigaConfronto("acquisti", Decimal("60.00"), Decimal("80.00"))
    assert riga.scarto == Decimal("20.00")


# --- fingerprint --------------------------------------------------------

def _fp(**overrides):
    campi = dict(
        data_esecuzione=datetime(2026, 7, 9, 8, 15, 32),
        importo=Decimal("-12.50"),
        impresa="PAYPAL *NETFLIX",
        conto="Current",
        valuta="EUR",
    )
    campi.update(overrides)
    return row_fingerprint(**campi)


def test_fingerprint_e_deterministico():
    assert _fp() == _fp()


def test_fingerprint_normalizza_maiuscole_spazi_e_decimali():
    assert _fp() == _fp(impresa="  paypal *netflix  ")
    assert _fp() == _fp(importo=Decimal("-12.5"))


def test_fingerprint_distingue_importi_e_secondi():
    assert _fp() != _fp(importo=Decimal("-12.51"))
    assert _fp() != _fp(data_esecuzione=datetime(2026, 7, 9, 8, 15, 33))


def test_assign_ids_distingue_righe_identiche():
    assert len(set(assign_ids(["aaa", "aaa", "bbb"]))) == 3


def test_assign_ids_e_stabile_tra_import_successivi():
    assert assign_ids(["aaa", "bbb", "aaa"]) == assign_ids(["aaa", "bbb", "aaa"])


def test_assign_ids_ignora_le_righe_extra_di_un_export_piu_ampio():
    # Un export piu' ampio contiene le stesse due occorrenze di "aaa" piu' altre
    # righe: gli ID assegnati ad "aaa" devono restare identici.
    stretto = assign_ids(["aaa", "aaa"])
    ampio = assign_ids(["zzz", "aaa", "yyy", "aaa", "www"])
    assert [i for i in ampio if i in stretto] == stretto


# --- parser Revolut -----------------------------------------------------

CSV = """Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance
Card Payment,Current,2026-07-09 08:15:32,2026-07-10 03:00:00,PAYPAL *NETFLIX,-12.50,0.00,EUR,COMPLETED,100.00
Card Payment,Current,2026-07-09 08:15:32,2026-07-10 03:00:00,PAYPAL *NETFLIX,-12.50,0.00,EUR,COMPLETED,87.50
Topup,Current,2026-07-08 10:00:00,2026-07-08 10:00:00,Top-up by *3131,500.00,0.00,EUR,COMPLETED,600.00
Card Payment,Current,2026-07-07 12:00:00,,Bar Rossi,-1.20,0.00,EUR,PENDING,99.00
Card Refund,Current,2026-07-06 02:00:00,2026-07-07 03:00:00,Amazon,25.00,0.00,EUR,COMPLETED,120.00
"""


@pytest.fixture
def csv_path(tmp_path) -> Path:
    percorso = tmp_path / "account-statement.csv"
    percorso.write_text(CSV, encoding="utf-8")
    return percorso


def test_importa_solo_i_tipi_inclusi_e_completed(csv_path):
    # scartati: Topup (non e' una spesa) e PENDING (importo ancora mutabile)
    assert len(parse_revolut_csv(csv_path)) == 3


def test_usa_started_date_non_completed_date(csv_path):
    assert parse_revolut_csv(csv_path)[0].data_esecuzione == datetime(2026, 7, 9, 8, 15, 32)


def test_importo_e_decimal_col_segno_del_csv(csv_path):
    assert parse_revolut_csv(csv_path)[0].importo == Decimal("-12.50")


def test_i_card_refund_sono_importati_con_importo_positivo(csv_path):
    rimborso = next(t for t in parse_revolut_csv(csv_path) if t.impresa == "Amazon")
    assert rimborso.importo == Decimal("25.00")


def test_un_type_sconosciuto_fa_fallire_l_import(tmp_path):
    righe = CSV.replace("Topup,Current", "Crypto Exchange,Current")
    percorso = tmp_path / "strano.csv"
    percorso.write_text(righe, encoding="utf-8")
    with pytest.raises(ValueError, match="Crypto Exchange"):
        parse_revolut_csv(percorso)


def test_due_righe_identiche_hanno_id_diversi(csv_path):
    netflix = [t for t in parse_revolut_csv(csv_path) if "NETFLIX" in t.impresa]
    assert len(netflix) == 2
    assert netflix[0].id_transazione != netflix[1].id_transazione


def test_reimportare_lo_stesso_csv_produce_gli_stessi_id(csv_path):
    primo = [t.id_transazione for t in parse_revolut_csv(csv_path)]
    secondo = [t.id_transazione for t in parse_revolut_csv(csv_path)]
    assert primo == secondo


def test_le_transazioni_nascono_senza_label(csv_path):
    assert all(t.label is None for t in parse_revolut_csv(csv_path))
