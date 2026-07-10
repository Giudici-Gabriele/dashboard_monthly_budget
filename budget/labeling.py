"""Libreria locale di pattern merchant -> label.

Primo filtro dell'etichettatura ibrida: solo i merchant che nessun pattern
riconosce finiscono all'API Anthropic. A regime la libreria intercetta la
quasi totalita' delle transazioni, quindi il costo API tende a zero.

Pattern e' definita in core.py (radice del grafo delle dipendenze) e qui viene
ri-esportata, cosi' i chiamati importano tutto da budget.labeling.
"""

from __future__ import annotations

from collections.abc import Sequence

import psycopg

from budget.core import Pattern

__all__ = ["Pattern", "match_pattern", "load_patterns", "save_pattern"]


def match_pattern(impresa: str, patterns: Sequence[Pattern]) -> Pattern | None:
    """Cerca il pattern che riconosce il merchant.

    Match per sottostringa, non per uguaglianza: i merchant nei CSV arrivano
    sporchi (`PAYPAL *NETFLIX`, `NETFLIX.COM AMSTERDAM`). Vince il pattern piu'
    lungo, cosi' una regola specifica (`bar rossi`) sovrascrive una generica
    (`bar`).
    """
    ago = impresa.lower()
    candidati = [p for p in patterns if p.pattern.lower() in ago]
    if not candidati:
        return None
    return max(candidati, key=lambda p: len(p.pattern))


def load_patterns(conn: psycopg.Connection) -> list[Pattern]:
    with conn.cursor() as cur:
        cur.execute("SELECT pattern, label, sottocategoria FROM merchant_pattern")
        return [Pattern(**riga) for riga in cur.fetchall()]


def save_pattern(conn: psycopg.Connection, pattern: Pattern) -> None:
    """Salva (o aggiorna) un pattern validato.

    La chiave si normalizza in minuscolo perche' match_pattern confronta in
    minuscolo: salvarla maiuscola la renderebbe irraggiungibile.
    """
    pattern.valida()
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO merchant_pattern (pattern, label, sottocategoria)
            VALUES (%s, %s, %s)
            ON CONFLICT (pattern) DO UPDATE
                SET label = EXCLUDED.label, sottocategoria = EXCLUDED.sottocategoria
            """,
            (pattern.pattern.lower(), pattern.label, pattern.sottocategoria),
        )
