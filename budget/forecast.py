"""Flusso 3: generazione del budget previsionale.

Media ponderata che pesa maggiormente i mesi recenti. I valori numerici dei
pesi NON sono definitivi: si parte da questa taratura e si aggiustano mese
per mese confrontando forecast e consuntivo, finche' la previsione converge.

Le sottocategorie one-shot (vacanze, eventi, esami, dentista) sono gia'
escluse a monte dalla query storico_per_label(escludi_one_shot=True).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

from budget import core

# offset in mesi (1 = ultimo mese chiuso) -> peso. Prima taratura, da affinare.
PESI: dict[int, float] = {1: 0.4, 2: 0.3, 3: 0.2, 4: 0.1}

_CENTESIMI = Decimal("0.01")


def _offset(anno_rif: int, mese_rif: int, anno: int, mese: int) -> int:
    return (anno_rif * 12 + mese_rif) - (anno * 12 + mese)


def _arrotonda(valore: Decimal) -> Decimal:
    return valore.quantize(_CENTESIMI, rounding=ROUND_HALF_UP)


def genera_forecast(
    storico: list[dict], anno: int, mese: int
) -> dict[str, Decimal]:
    """Budget previsionale per label a partire dallo storico degli ultimi mesi.

    Tre regole: le MANUAL_ONLY_LABELS (tasse) sono proposte a 0 e inserite a
    mano dall'utente; le SUBSCRIPTION_LABELS sono importi fissi, riportati
    dall'ultimo mese disponibile senza media; tutto il resto e' media ponderata
    che rinormalizza i pesi quando mancano mesi.
    """
    if not storico:
        return {}

    df = pd.DataFrame(storico)
    df["offset"] = df.apply(
        lambda r: _offset(anno, mese, int(r["anno"]), int(r["mese"])), axis=1
    )
    df = df[df["offset"].isin(list(PESI))]

    forecast: dict[str, Decimal] = {}
    for label, gruppo in df.groupby("label"):
        if label in core.MANUAL_ONLY_LABELS:
            # Il codice non puo' prevederle: l'utente le inserisce a mano.
            forecast[label] = Decimal("0.00")
        elif label in core.SUBSCRIPTION_LABELS:
            # Importi fissi: riporta l'ultimo mese disponibile, senza media.
            ultimo = gruppo.loc[gruppo["offset"].idxmin()]
            forecast[label] = _arrotonda(Decimal(ultimo["speso"]))
        else:
            numeratore = sum(
                Decimal(r["speso"]) * Decimal(str(PESI[r["offset"]]))
                for _, r in gruppo.iterrows()
            )
            denominatore = sum(
                Decimal(str(PESI[o])) for o in gruppo["offset"].unique()
            )
            forecast[label] = _arrotonda(numeratore / denominatore)

    return forecast
