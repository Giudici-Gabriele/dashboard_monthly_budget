"""Flussi 2 e 4: analisi del mese e dashboard con sintesi narrativa.

Uso:  python scripts/analyze_month.py            # mese corrente
      python scripts/analyze_month.py 2026 06    # mese specifico

Script sottile: solo orchestrazione di moduli gia' testati.
"""

from __future__ import annotations

import sys
from datetime import date

from budget.core import load_settings
from budget.db import confronto_mensile, connect, storico_per_label
from budget.labeling import build_client
from budget.narrative import genera_sintesi
from budget.render import render_dashboard


def _periodo(argv: list[str]) -> tuple[int, int]:
    if len(argv) == 3:
        return int(argv[1]), int(argv[2])
    oggi = date.today()
    return oggi.year, oggi.month


def main(argv: list[str]) -> int:
    anno, mese = _periodo(argv)
    settings = load_settings()

    with connect(settings.supabase_dsn) as conn:
        righe = confronto_mensile(conn, anno, mese)
        if not righe:
            print(f"Nessun dato per {anno}-{mese:02d}. Hai importato il CSV?")
            return 1
        storico = storico_per_label(conn, anno, mese, n_mesi=6, escludi_one_shot=False)

    print(f"Analisi {anno}-{mese:02d}: {len(righe)} categorie")
    print("Generazione della sintesi narrativa...")
    sintesi = genera_sintesi(
        build_client(settings.anthropic_api_key), righe, storico, anno, mese
    )

    percorso = render_dashboard(righe, anno, mese, sintesi, settings.output_dir)
    print(f"Dashboard: {percorso}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
