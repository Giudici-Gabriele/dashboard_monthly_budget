"""Flussi 2 e 4: analisi del mese e dashboard con sintesi narrativa.

Uso:  python scripts/analyze_month.py            # mese corrente
      python scripts/analyze_month.py 2026 06    # mese specifico

Script sottile: solo orchestrazione di moduli gia' testati.
"""

from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal, InvalidOperation

from budget.core import load_settings
from budget.db import (
    confronto_mensile,
    connect,
    get_incasso,
    save_incasso,
    storico_per_label,
)
from budget.forecast import genera_forecast
from budget.labeling import build_client
from budget.narrative import genera_sintesi
from budget.render import render_dashboard


def _periodo(argv: list[str]) -> tuple[int, int]:
    if len(argv) == 3:
        return int(argv[1]), int(argv[2])
    oggi = date.today()
    return oggi.year, oggi.month


def _mese_successivo(anno: int, mese: int) -> tuple[int, int]:
    return (anno + 1, 1) if mese == 12 else (anno, mese + 1)


def _chiedi_incasso(anno: int, mese: int) -> Decimal:
    """Chiede l'incasso del mese finche' non e' un importo valido."""
    while True:
        risposta = input(f"Incasso di {anno}-{mese:02d} (EUR): ").strip().replace(",", ".")
        try:
            return Decimal(risposta).quantize(Decimal("0.01"))
        except InvalidOperation:
            print("  Importo non valido. Riprova.")


def main(argv: list[str]) -> int:
    anno, mese = _periodo(argv)
    settings = load_settings()
    anno_p, mese_p = _mese_successivo(anno, mese)

    with connect(settings.supabase_dsn) as conn:
        righe = confronto_mensile(conn, anno, mese)
        if not righe:
            print(f"Nessun dato per {anno}-{mese:02d}. Importa il csv")
            return 1
        storico = storico_per_label(conn, anno, mese, n_mesi=6, escludi_one_shot=False)

        # Incasso: salvato a DB, chiesto una volta se manca per il mese.
        incasso = get_incasso(conn, anno, mese)
        if incasso is None:
            incasso = _chiedi_incasso(anno, mese)
            save_incasso(conn, anno, mese, incasso)
            conn.commit()

        # Forecast del mese successivo, sulla stessa dashboard.
        storico_forecast = storico_per_label(
            conn, anno_p, mese_p, n_mesi=4, escludi_one_shot=True
        )
        forecast_prossimo = genera_forecast(storico_forecast, anno_p, mese_p)

    print(f"Analisi {anno}-{mese:02d}: {len(righe)} categorie")
    print("Generazione della sintesi narrativa...")
    sintesi = genera_sintesi(
        build_client(settings.anthropic_api_key), righe, storico, anno, mese
    )

    percorso = render_dashboard(
        righe, anno, mese, sintesi, incasso, forecast_prossimo, settings.output_dir
    )
    print(f"Dashboard: {percorso}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
