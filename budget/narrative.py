"""Flusso 4: sintesi narrativa del mese, prodotta da Claude.

Registro descrittivo, non prescrittivo (README §9): racconta dove si e' rientrati
o sforato e quali tendenze emergono, senza consigli ne' alert. Il modello riceve
anche i totali storici per label, cosi' puo' cogliere i trend ("cene in aumento
per il terzo mese di fila") e non solo la fotografia del mese.

thinking adattivo con effort "medium": e' un compito di scrittura, non una
classificazione. I blocchi thinking arrivano con testo vuoto (default
display "omitted"), quindi vanno filtrati per tipo prima di leggere il testo.
"""

from __future__ import annotations

from collections.abc import Sequence

import anthropic

from budget.core import MODELLO, RigaConfronto

SYSTEM = """Sei un consulente finanziario. Scrivi il commento di una dashboard di budget personale.

Il registro e' descrittivo, non prescrittivo: racconta dove si e' rientrati nel
budget, dove si e' sforato, cosa spicca, e quali tendenze emergono confrontando
il mese corrente con i precedenti.


Non dare consigli, non suggerire azioni correttive, non emettere alert.
Non dire all'utente cosa dovrebbe fare.

un breve paragrafo introduttivo o tre paragrafi in italiano, fai un elenco puntato. 
Cita gli importi in euro. Gli importi in grassetto."""


def _blocco_confronto(righe: Sequence[RigaConfronto]) -> str:
    return "\n".join(
        f"- {r.label}: previsto {r.previsto}, effettivo {r.effettivo}, "
        f"scarto {r.scarto:+}"
        for r in righe
    )


def _blocco_storico(storico: list[dict]) -> str:
    if not storico:
        return "(nessun dato storico disponibile)"
    return "\n".join(
        f"- {r['anno']}-{r['mese']:02d} {r['label']}: {r['speso']}" for r in storico
    )


def genera_sintesi(
    client: anthropic.Anthropic,
    righe: Sequence[RigaConfronto],
    storico: list[dict],
    anno: int,
    mese: int,
) -> str:
    prompt = f"""Mese di riferimento: {anno}-{mese:02d}

Confronto previsto vs effettivo del mese corrente:
{_blocco_confronto(righe)}

Totali per label dei mesi precedenti:
{_blocco_storico(storico)}"""

    risposta = client.messages.create(
        model=MODELLO,
        max_tokens=4000,
        thinking={"type": "adaptive"},
        output_config={"effort": "medium"},
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    # I blocchi thinking arrivano con testo vuoto: si tiene solo il testo.
    return "\n".join(b.text for b in risposta.content if b.type == "text").strip()
