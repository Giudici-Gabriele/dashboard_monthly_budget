"""Rendering della dashboard HTML.

Il confronto previsto-vs-effettivo per label e' un confronto di magnitudine tra
due serie sulle stesse categorie: barre raggruppate, un solo asse Y, legenda
sempre presente (l'identita' non e' mai affidata al solo colore). L'aqua della
serie "effettivo" sta sotto 3:1 di contrasto su superficie chiara, quindi vale
la relief rule: la tabella dei valori sotto il grafico e' sempre inclusa.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from budget.core import RigaConfronto

_TEMPLATES = Path(__file__).parent / "templates"

_MESI = (
    "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
    "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre",
)


def _euro(valore: Decimal) -> str:
    testo = f"{valore:,.2f}".replace(",", " ").replace(".", ",")
    return f"{testo} €"


def _environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(_TEMPLATES),
        autoescape=select_autoescape(["html"]),
    )
    env.filters["euro"] = _euro
    return env


def render_dashboard(
    righe: Sequence[RigaConfronto],
    anno: int,
    mese: int,
    sintesi: str,
    output_dir: Path,
) -> Path:
    totale_previsto = sum((r.previsto for r in righe), Decimal("0"))
    totale_effettivo = sum((r.effettivo for r in righe), Decimal("0"))

    # I paragrafi si separano qui, in Python: nel template Jinja "\n\n" in un
    # literal non e' un newline reale.
    paragrafi = sintesi.split("\n\n")

    html = _environment().get_template("dashboard.html.j2").render(
        righe=righe,
        anno=anno,
        mese_nome=_MESI[mese - 1],
        paragrafi=paragrafi,
        totale_previsto=_euro(totale_previsto),
        totale_effettivo=_euro(totale_effettivo),
        scarto_totale=totale_effettivo - totale_previsto,
        dati_grafico={
            "labels": [r.label for r in righe],
            "previsto": [float(r.previsto) for r in righe],
            "effettivo": [float(r.effettivo) for r in righe],
        },
    )

    percorso = Path(output_dir) / f"dashboard-{anno}-{mese:02d}.html"
    percorso.write_text(html, encoding="utf-8")
    return percorso


def render_budget(
    voci: Mapping[str, Decimal], anno: int, mese: int, output_dir: Path
) -> Path:
    """HTML del budget previsionale: una tabella, non un grafico. Un budget e'
    una lista di importi preventivati, non un confronto; il grafico arriva a
    fine mese con la dashboard. Voci ordinate per importo decrescente."""
    ordinate = sorted(voci.items(), key=lambda kv: kv[1], reverse=True)
    html = _environment().get_template("budget.html.j2").render(
        voci=ordinate,
        anno=anno,
        mese_nome=_MESI[mese - 1],
        totale=sum(voci.values(), Decimal("0")),
    )
    percorso = Path(output_dir) / f"budget-{anno}-{mese:02d}.html"
    percorso.write_text(html, encoding="utf-8")
    return percorso
