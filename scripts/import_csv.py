"""Flusso 1: import CSV Revolut, etichettatura ibrida, caricamento a DB.

Uso:  python scripts/import_csv.py

Script sottile: nessuna business logic, solo orchestrazione. Ogni pezzo che
chiama e' gia' testato nei moduli budget/.
"""

from __future__ import annotations

import shutil
import sys

from budget.core import load_settings, parse_revolut_csv
from budget.db import apply_schema, connect, insert_transazioni
from budget.labeling import (
    build_client,
    conferma,
    load_patterns,
    match_pattern,
    propose_label,
    save_pattern,
)


def main() -> int:
    settings = load_settings()

    csv_files = sorted(settings.data_dir.glob("*.csv"))
    if not csv_files:
        print(f"Nessun CSV in {settings.data_dir}. Depositane uno e rilancia.")
        return 1

    client = build_client(settings.anthropic_api_key)

    with connect(settings.supabase_dsn) as conn:
        apply_schema(conn, settings.schema_path)
        conn.commit()
        patterns = load_patterns(conn)

        for percorso in csv_files:
            print(f"\n=== {percorso.name} ===")
            transazioni = parse_revolut_csv(percorso)
            print(f"{len(transazioni)} transazioni Card Payment/Card Refund COMPLETED")

            etichettate = []
            for tx in transazioni:
                trovato = match_pattern(tx.impresa, patterns)
                if trovato is None:
                    # Solo i merchant che nessun pattern riconosce arrivano
                    # all'API; la conferma umana valida prima di salvare.
                    proposta = propose_label(client, tx.impresa)
                    nuovo = conferma(tx.impresa, proposta)
                    save_pattern(conn, nuovo)
                    conn.commit()
                    patterns.append(nuovo)
                    trovato = nuovo
                etichettate.append(trovato)

            inserite = insert_transazioni(
                conn,
                [
                    tx.etichettata(p.label, p.sottocategoria)
                    for tx, p in zip(transazioni, etichettate, strict=True)
                ],
            )
            conn.commit()
            duplicate = len(transazioni) - inserite
            print(f"Inserite {inserite}, gia' presenti {duplicate}")

            processed = settings.data_dir / "processed"
            processed.mkdir(exist_ok=True)
            shutil.move(str(percorso), processed / percorso.name)
            print(f"Spostato in {processed}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
