import json
import re
from decimal import Decimal

from budget.core import RigaConfronto
from budget.render import render_dashboard

RIGHE = [
    RigaConfronto("acquisti", Decimal("60.00"), Decimal("80.00")),
    RigaConfronto("lifestyle", Decimal("200.00"), Decimal("150.00")),
]
INCASSO = Decimal("500.00")
FORECAST = {"lifestyle": Decimal("360.00"), "acquisti": Decimal("160.00")}


def _render(tmp_path, sintesi="Sintesi."):
    return render_dashboard(
        RIGHE, 2026, 7, sintesi, INCASSO, FORECAST, tmp_path
    ).read_text(encoding="utf-8")


def test_scrive_un_file_html(tmp_path):
    percorso = render_dashboard(RIGHE, 2026, 7, "x", INCASSO, FORECAST, tmp_path)
    assert percorso.exists()
    assert percorso.name == "dashboard-2026-07.html"


def test_i_quattro_kpi(tmp_path):
    # previsto tot 260, effettivo tot 230; budget-speso 30; incasso-speso 270.
    html = _render(tmp_path)
    assert "260,00" in html  # budget mensile
    assert "230,00" in html  # speso nel mese
    assert "30,00" in html  # budget - speso
    assert "270,00" in html  # incassato - speso


def test_inietta_i_dati_del_grafico_barre(tmp_path):
    html = _render(tmp_path)
    match = re.search(r'id="chart-data"[^>]*>(.*?)</script>', html, re.S)
    dati = json.loads(match.group(1))
    assert dati["labels"] == ["acquisti", "lifestyle"]
    assert dati["previsto"] == [60.0, 200.0]
    assert dati["effettivo"] == [80.0, 150.0]


def test_inietta_i_dati_della_torta(tmp_path):
    # La torta mostra l'effettivo per categoria (la % la calcola il grafico).
    html = _render(tmp_path)
    match = re.search(r'id="donut-data"[^>]*>(.*?)</script>', html, re.S)
    dati = json.loads(match.group(1))
    assert dati["labels"] == ["acquisti", "lifestyle"]
    assert dati["valori"] == [80.0, 150.0]


def test_include_la_tabella_previsto_e_speso(tmp_path):
    html = _render(tmp_path)
    assert "<table" in html
    assert "80,00" in html


def test_sintesi_a_bullet_e_grassetto(tmp_path):
    # La sintesi di Claude arriva come markdown minimo: paragrafo + bullet + **bold**.
    sintesi = "Riepilogo del mese.\n\n- Lifestyle sfora di **112 €**.\n- Acquisti in linea."
    html = _render(tmp_path, sintesi)
    assert "<p>Riepilogo del mese.</p>" in html
    assert "<ul>" in html and "<li>" in html
    assert "<strong>112 €</strong>" in html


def test_sintesi_ignora_gli_heading_markdown(tmp_path):
    # Claude a volte apre con "# Titolo": va reso senza il cancelletto letterale.
    html = _render(tmp_path, "# Riepilogo di giugno\n\nTesto.")
    assert "<p>Riepilogo di giugno</p>" in html
    assert "#" not in html.split("Riepilogo di giugno")[0][-40:]


def test_sintesi_rimuove_i_marcatori_bold_spaiati(tmp_path):
    # Claude a volte lascia ** orfani: non devono comparire letterali.
    html = _render(tmp_path, "Scarto di **112 €** e resto**.")
    assert "<strong>112 €</strong>" in html
    assert "**" not in html.split("resto")[1][:20]


def test_sezione_previsto_prossimo_mese(tmp_path):
    html = _render(tmp_path)
    assert "prossimo mese" in html.lower()
    match = re.search(r'id="forecast-data"[^>]*>(.*?)</script>', html, re.S)
    dati = json.loads(match.group(1))
    # ordinato per importo decrescente: lifestyle (360) prima di acquisti (160).
    assert dati["labels"] == ["lifestyle", "acquisti"]
    assert dati["valori"] == [360.0, 160.0]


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
