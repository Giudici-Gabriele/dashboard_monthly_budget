from decimal import Decimal

from budget.forecast import PESI, genera_forecast


def _riga(anno, mese, label, speso):
    return {"anno": anno, "mese": mese, "label": label, "speso": Decimal(speso)}


def test_i_pesi_favoriscono_i_mesi_recenti():
    assert PESI[1] > PESI[2] > PESI[3] > PESI[4]


def test_media_ponderata_su_quattro_mesi():
    storico = [
        _riga(2026, 3, "acquisti", "100"),  # -4  peso 0.1
        _riga(2026, 4, "acquisti", "100"),  # -3  peso 0.2
        _riga(2026, 5, "acquisti", "100"),  # -2  peso 0.3
        _riga(2026, 6, "acquisti", "200"),  # -1  peso 0.4
    ]
    forecast = genera_forecast(storico, 2026, 7)
    # 100*0.1 + 100*0.2 + 100*0.3 + 200*0.4 = 140
    assert forecast["acquisti"] == Decimal("140.00")


def test_i_pesi_si_rinormalizzano_se_mancano_mesi():
    storico = [
        _riga(2026, 5, "acquisti", "100"),  # -2  peso 0.3
        _riga(2026, 6, "acquisti", "200"),  # -1  peso 0.4
    ]
    forecast = genera_forecast(storico, 2026, 7)
    # (100*0.3 + 200*0.4) / 0.7 = 157.14
    assert forecast["acquisti"] == Decimal("157.14")


def test_le_subscription_restano_invariate_dall_ultimo_mese():
    storico = [
        _riga(2026, 5, "subscription svago", "10"),
        _riga(2026, 6, "subscription svago", "18"),
    ]
    forecast = genera_forecast(storico, 2026, 7)
    assert forecast["subscription svago"] == Decimal("18.00")


def test_le_tasse_sono_proposte_a_zero_per_l_inserimento_manuale():
    storico = [_riga(2026, 6, "tasse", "500")]
    forecast = genera_forecast(storico, 2026, 7)
    assert forecast["tasse"] == Decimal("0.00")


def test_il_cambio_anno_e_gestito():
    storico = [_riga(2025, 12, "acquisti", "100")]
    forecast = genera_forecast(storico, 2026, 1)
    assert forecast["acquisti"] == Decimal("100.00")


def test_ignora_i_mesi_fuori_finestra():
    # -5 mesi (fuori dai pesi 1..4) non deve entrare nella media.
    storico = [
        _riga(2026, 2, "acquisti", "999"),  # -5, ignorato
        _riga(2026, 6, "acquisti", "50"),  # -1, peso 0.4
    ]
    forecast = genera_forecast(storico, 2026, 7)
    assert forecast["acquisti"] == Decimal("50.00")


def test_label_diverse_convivono_nello_stesso_forecast():
    storico = [
        _riga(2026, 6, "acquisti", "100"),
        _riga(2026, 6, "subscription svago", "18"),
        _riga(2026, 6, "tasse", "500"),
    ]
    forecast = genera_forecast(storico, 2026, 7)
    assert forecast == {
        "acquisti": Decimal("100.00"),
        "subscription svago": Decimal("18.00"),
        "tasse": Decimal("0.00"),
    }


def test_storico_vuoto_da_forecast_vuoto():
    assert genera_forecast([], 2026, 7) == {}
