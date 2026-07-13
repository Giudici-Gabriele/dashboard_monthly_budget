"""Libreria locale di pattern merchant -> label.

Primo filtro dell'etichettatura ibrida: solo i merchant che nessun pattern
riconosce finiscono all'API Anthropic. A regime la libreria intercetta la
quasi totalita' delle transazioni, quindi il costo API tende a zero.

Pattern e' definita in core.py (radice del grafo delle dipendenze) e qui viene
ri-esportata, cosi' i chiamati importano tutto da budget.labeling.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import anthropic
import psycopg
from pydantic import BaseModel

from budget import core
from budget.core import MODELLO, Pattern

__all__ = [
    "Pattern",
    "match_pattern",
    "load_patterns",
    "save_pattern",
    "Proposta",
    "build_client",
    "propose_label",
    "conferma",
]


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


# --------------- proposta via API per i merchant sconosciuti ---------------
#
# Secondo filtro dell'etichettatura ibrida: solo i merchant che nessun pattern
# locale riconosce arrivano qui. Si usa messages.parse() con un modello Pydantic
# (sostituzione supportata del prefill), effort "low" perche' e' una
# classificazione breve. Niente sampling params, niente cache_control: il system
# prompt (~300 token) e' sotto la soglia minima cacheabile.


class Proposta(BaseModel):
    label: str
    sottocategoria: str | None
    motivazione: str


def _tassonomia_testuale() -> str:
    righe = []
    for label, figli in core.LABELS.items():
        if figli:
            righe.append(
                f"- {label} (sottocategorie opzionali: {', '.join(figli)})"
            )
        else:
            righe.append(f"- {label} (nessuna sottocategoria: usa null)")
    return "\n".join(righe)


SYSTEM = f"""Classifichi transazioni bancarie di un budget personale italiano.

Tassonomia canonica, l'unica ammessa:
{_tassonomia_testuale()}

Regole:
- La sottocategoria e' un raffinamento opzionale: se la label ha sottocategorie
  e una descrive bene la spesa scegline una, altrimenti lascia sottocategoria a
  null (es. un bar generico e' "lifestyle" senza sottocategoria).
- Se la label non ha sottocategorie, sottocategoria deve essere null.
- Non inventare label o sottocategorie fuori dalla lista.
- I nomi dei merchant arrivano sporchi (es. "PAYPAL *NETFLIX"): estrai il
  merchant reale prima di classificare.
- motivazione: una frase breve sul perche' di questa scelta.
"""


def build_client(api_key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key)


def propose_label(client: anthropic.Anthropic, impresa: str) -> Proposta:
    risposta = client.messages.parse(
        model=MODELLO,
        max_tokens=1024,
        output_config={"effort": "low"},
        system=SYSTEM,
        messages=[{"role": "user", "content": f"Merchant: {impresa}"}],
        output_format=Proposta,
    )
    proposta = risposta.parsed_output
    if not core.is_valid(proposta.label, proposta.sottocategoria):
        raise ValueError(
            f"Proposta non valida per {impresa!r}: "
            f"({proposta.label!r}, {proposta.sottocategoria!r})"
        )
    return proposta


# --------------------- conferma umana a terminale --------------------------
#
# Terzo passo dell'etichettatura ibrida: la proposta di Claude non entra nella
# libreria finche' l'utente non la conferma o la corregge. Cosi' un'etichetta
# sbagliata non si cristallizza e si propaga in silenzio. Il volume di merchant
# nuovi e' basso (pochi al mese), quindi l'interattivita' non pesa sul ciclo.
# input_fn e print_fn sono iniettabili: e' cio' che rende il loop testabile
# senza terminale.


def _chiedi_label(
    input_fn: Callable[[str], str], print_fn: Callable[..., None]
) -> str:
    while True:
        print_fn("Label ammesse: " + ", ".join(core.all_labels()))
        label = input_fn("Label: ").strip()
        if label in core.LABELS:
            return label
        print_fn(f"  '{label}' non e' una label valida. Riprova.")


def _chiedi_sottocategoria(
    label: str, input_fn: Callable[[str], str], print_fn: Callable[..., None]
) -> str | None:
    # La sottocategoria e' opzionale anche per le label con figli: Invio la
    # lascia vuota (es. "bar rossi" -> lifestyle e basta).
    figli = core.LABELS[label]
    if not figli:
        return None
    while True:
        print_fn("Sottocategorie ammesse: " + ", ".join(figli) + "  [Invio = nessuna]")
        sub = input_fn("Sottocategoria: ").strip()
        if not sub:
            return None
        if sub in figli:
            return sub
        print_fn(f"  '{sub}' non e' valida per {label}. Riprova.")


def conferma(
    impresa: str,
    proposta: Proposta,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[..., None] = print,
) -> Pattern:
    print_fn(f"\nMerchant sconosciuto: {impresa}")
    etichetta = proposta.label
    if proposta.sottocategoria:
        etichetta += f" / {proposta.sottocategoria}"
    print_fn(f"  Claude propone: {etichetta}  ({proposta.motivazione})")

    risposta = input_fn("  Confermi? [Invio = si', n = correggi]: ").strip().lower()
    if risposta == "n":
        label = _chiedi_label(input_fn, print_fn)
        sottocategoria = _chiedi_sottocategoria(label, input_fn, print_fn)
    else:
        label, sottocategoria = proposta.label, proposta.sottocategoria

    # Il pattern deve essere una sottostringa del merchant, altrimenti non
    # aggancerebbe mai la riga che si sta etichettando (es. "hbomax" salvato su
    # "Max"): si ripete finche' non lo e'. L'Invio sul default e' sempre valido.
    default = impresa.lower()
    while True:
        pattern = input_fn(f"  Pattern da salvare [{default}]: ").strip().lower() or default
        if pattern in default:
            break
        print_fn(f"  '{pattern}' non compare in '{impresa}': non aggancerebbe questo merchant. Riprova.")
    return Pattern(pattern, label, sottocategoria).valida()
