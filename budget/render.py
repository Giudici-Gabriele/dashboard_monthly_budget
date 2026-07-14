"""Rendering della dashboard HTML.

Il confronto previsto-vs-effettivo per label e' un confronto di magnitudine tra
due serie sulle stesse categorie: barre raggruppate, un solo asse Y, legenda
sempre presente (l'identita' non e' mai affidata al solo colore). L'aqua della
serie "effettivo" sta sotto 3:1 di contrasto su superficie chiara, quindi vale
la relief rule: la tabella dei valori sotto il grafico e' sempre inclusa.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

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


_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _inline(testo: str) -> str:
    """Testo di una riga -> HTML: escape del contenuto, poi **x** -> <strong>.
    I marcatori ** spaiati che Claude a volte lascia vengono rimossi."""
    pezzi = _BOLD.split(testo)
    out = []
    for i, p in enumerate(pezzi):
        if i % 2:
            out.append(f"<strong>{escape(p)}</strong>")
        else:
            out.append(str(escape(p.replace("**", ""))))
    return "".join(out)


def _sintesi_html(sintesi: str) -> Markup:
    """Converte il markdown minimo della sintesi di Claude (paragrafo introduttivo,
    righe puntate `- ...`, `**grassetto**`) in HTML sicuro: <p>, <ul><li>, <strong>."""
    parti: list[str] = []
    bullet: list[str] = []

    def _scarica() -> None:
        if bullet:
            parti.append("<ul>" + "".join(f"<li>{b}</li>" for b in bullet) + "</ul>")
            bullet.clear()

    for riga in sintesi.strip().split("\n"):
        testo = riga.strip()
        if not testo:
            _scarica()
        elif testo[:2] in ("- ", "* ") or testo.startswith("•"):
            bullet.append(_inline(testo.lstrip("-*• ").strip()))
        elif testo.startswith("#"):
            # Heading markdown di Claude: la sezione ha gia' il suo <h2>,
            # quindi si rende come paragrafo senza il cancelletto.
            _scarica()
            parti.append(f"<p>{_inline(testo.lstrip('# ').strip())}</p>")
        else:
            _scarica()
            parti.append(f"<p>{_inline(testo)}</p>")
    _scarica()
    return Markup("".join(parti))


def render_dashboard(
    righe: Sequence[RigaConfronto],
    anno: int,
    mese: int,
    sintesi: str,
    incasso: Decimal,
    forecast_prossimo: Mapping[str, Decimal],
    output_dir: Path,
) -> Path:
    totale_previsto = sum((r.previsto for r in righe), Decimal("0"))
    totale_effettivo = sum((r.effettivo for r in righe), Decimal("0"))
    budget_meno_speso = totale_previsto - totale_effettivo
    incasso_meno_speso = incasso - totale_effettivo

    # Didascalia sotto la torta: le prime tre categorie per quota di spesa.
    # Il totale e i totali per categoria vivono ormai nei KPI e nella tabella,
    # la torta racconta solo dove sono finiti i soldi in percentuale.
    quote = sorted(
        ((r.label, r.effettivo) for r in righe if r.effettivo > 0),
        key=lambda kv: kv[1],
        reverse=True,
    )
    torta_caption = " · ".join(
        f"{label} {round(importo / totale_effettivo * 100)}%"
        for label, importo in quote[:3]
    ) if totale_effettivo > 0 else ""

    # Voci del forecast del mese successivo, ordinate per importo decrescente.
    forecast_ordinato = sorted(
        forecast_prossimo.items(), key=lambda kv: kv[1], reverse=True
    )
    mese_p = mese % 12 + 1
    anno_p = anno + (1 if mese == 12 else 0)

    html = _environment().get_template("dashboard.html.j2").render(
        righe=righe,
        anno=anno,
        mese_nome=_MESI[mese - 1],
        sintesi_html=_sintesi_html(sintesi),
        # KPI
        kpi_budget=_euro(totale_previsto),
        kpi_speso=_euro(totale_effettivo),
        kpi_budget_speso=_euro(budget_meno_speso),
        kpi_incasso_speso=_euro(incasso_meno_speso),
        budget_meno_speso=budget_meno_speso,
        incasso_meno_speso=incasso_meno_speso,
        # grafico a barre previsto vs effettivo
        dati_grafico={
            "labels": [r.label for r in righe],
            "previsto": [float(r.previsto) for r in righe],
            "effettivo": [float(r.effettivo) for r in righe],
        },
        # torta: effettivo per categoria (la % la calcola il grafico)
        dati_torta={
            "labels": [r.label for r in righe],
            "valori": [float(r.effettivo) for r in righe],
        },
        torta_caption=torta_caption,
        # previsto prossimo mese
        mese_prossimo_nome=_MESI[mese_p - 1],
        anno_prossimo=anno_p,
        forecast_righe=forecast_ordinato,
        dati_forecast={
            "labels": [label for label, _ in forecast_ordinato],
            "valori": [float(importo) for _, importo in forecast_ordinato],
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
