"""Flusso 3: generazione del budget previsionale. Lancio manuale a inizio mese.

Uso:  python scripts/generate_budget.py            # mese corrente
      python scripts/generate_budget.py 2026 08    # mese specifico

Script sottile: la logica (forecast, storico, salvataggio) vive nei moduli;
qui c'e' solo orchestrazione e il passo interattivo di revisione.
"""

from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal, InvalidOperation

from budget import core
from budget.core import load_settings
from budget.db import connect, save_budget, storico_per_label
from budget.forecast import genera_forecast
from budget.render import render_budget


def _periodo(argv: list[str]) -> tuple[int, int]:
    if len(argv) == 3:
        return int(argv[1]), int(argv[2])
    oggi = date.today()
    return oggi.year, oggi.month


def _rivedi(voci: dict[str, Decimal]) -> dict[str, Decimal]:
    """Human-in-the-loop: l'utente conferma o corregge ogni voce proposta dal
    forecast, e inserisce a mano le spese che il codice non puo' prevedere
    (es. tasse note in anticipo)."""
    print("\nProposta del forecast:")
    for label in core.all_labels():
        proposto = voci.get(label, Decimal("0.00"))
        nota = "  <- da inserire a mano" if label in core.MANUAL_ONLY_LABELS else ""
        print(f"  {label:<26} {proposto:>10}{nota}")

    print("\nInvio per accettare, oppure digita il nuovo importo.")
    riviste: dict[str, Decimal] = {}
    for label in core.all_labels():
        proposto = voci.get(label, Decimal("0.00"))
        while True:
            risposta = input(f"  {label} [{proposto}]: ").strip().replace(",", ".")
            if not risposta:
                riviste[label] = proposto
                break
            try:
                riviste[label] = Decimal(risposta).quantize(Decimal("0.01"))
                break
            except InvalidOperation:
                print("    Importo non valido. Riprova.")
    return riviste


def main(argv: list[str]) -> int:
    anno, mese = _periodo(argv)
    settings = load_settings()

    with connect(settings.supabase_dsn) as conn:
        storico = storico_per_label(conn, anno, mese, n_mesi=4, escludi_one_shot=True)
        if not storico:
            print(f"Nessuno storico nei 4 mesi prima di {anno}-{mese:02d}.")
            print("Il forecast partira' da zero: inserisci gli importi a mano.")

        voci = _rivedi(genera_forecast(storico, anno, mese))
        save_budget(conn, anno, mese, voci)
        conn.commit()

    percorso = render_budget(voci, anno, mese, settings.output_dir)
    print(f"\nBudget salvato a DB. HTML: {percorso}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
