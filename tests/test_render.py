import json
import re
from decimal import Decimal

from budget.core import RigaConfronto
from budget.render import render_dashboard

RIGHE = [
    RigaConfronto("acquisti", Decimal("60.00"), Decimal("80.00")),
    RigaConfronto("lifestyle", Decimal("200.00"), Decimal("150.00")),
]


def test_scrive_un_file_html(tmp_path):
    percorso = render_dashboard(RIGHE, 2026, 7, "Sintesi di prova.", tmp_path)
    assert percorso.exists()
    assert percorso.name == "dashboard-2026-07.html"


def test_inietta_i_dati_come_json_valido(tmp_path):
    html = render_dashboard(RIGHE, 2026, 7, "x", tmp_path).read_text(encoding="utf-8")
    match = re.search(r'id="chart-data"[^>]*>(.*?)</script>', html, re.S)
    dati = json.loads(match.group(1))
    assert dati["labels"] == ["acquisti", "lifestyle"]
    assert dati["previsto"] == [60.0, 200.0]
    assert dati["effettivo"] == [80.0, 150.0]


def test_include_la_tabella_dei_valori(tmp_path):
    # relief rule: l'aqua e' sotto 3:1 su superficie chiara, i valori
    # devono essere leggibili anche senza distinguere i colori.
    html = render_dashboard(RIGHE, 2026, 7, "x", tmp_path).read_text(encoding="utf-8")
    assert "<table" in html
    assert "80,00" in html


def test_include_la_sintesi_narrativa(tmp_path):
    html = render_dashboard(RIGHE, 2026, 7, "Le cene sono in aumento.", tmp_path).read_text(
        encoding="utf-8"
    )
    assert "Le cene sono in aumento." in html


def test_i_paragrafi_della_sintesi_sono_separati(tmp_path):
    # Split fatto in Python: due paragrafi -> due <p> distinti.
    html = render_dashboard(
        RIGHE, 2026, 7, "Primo paragrafo.\n\nSecondo paragrafo.", tmp_path
    ).read_text(encoding="utf-8")
    assert "<p>Primo paragrafo.</p>" in html
    assert "<p>Secondo paragrafo.</p>" in html


def test_include_la_legenda_per_due_serie(tmp_path):
    html = render_dashboard(RIGHE, 2026, 7, "x", tmp_path).read_text(encoding="utf-8")
    assert "legend" in html


def test_i_totali_sono_corretti(tmp_path):
    html = render_dashboard(RIGHE, 2026, 7, "x", tmp_path).read_text(encoding="utf-8")
    assert "260,00" in html  # previsto totale
    assert "230,00" in html  # effettivo totale


# ------------------------- budget previsionale (Task 15) -------------------


def test_render_budget_scrive_il_file(tmp_path):
    from budget.render import render_budget

    percorso = render_budget({"acquisti": Decimal("150.00")}, 2026, 8, tmp_path)
    assert percorso.name == "budget-2026-08.html"
    html = percorso.read_text(encoding="utf-8")
    assert "acquisti" in html
    assert "150,00" in html


def test_render_budget_ordina_per_importo_decrescente(tmp_path):
    from budget.render import render_budget

    voci = {"acquisti": Decimal("50.00"), "lifestyle": Decimal("300.00")}
    html = render_budget(voci, 2026, 8, tmp_path).read_text(encoding="utf-8")
    # lifestyle (300) deve comparire prima di acquisti (50) nella tabella.
    assert html.index("lifestyle") < html.index("acquisti")
