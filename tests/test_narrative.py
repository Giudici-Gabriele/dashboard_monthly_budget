from decimal import Decimal
from types import SimpleNamespace

from budget import core
from budget.core import RigaConfronto
from budget.narrative import genera_sintesi

RIGHE = [RigaConfronto("lifestyle", Decimal("300.00"), Decimal("412.50"))]
STORICO = [
    {"anno": 2026, "mese": 5, "label": "lifestyle", "speso": Decimal("280.00")},
    {"anno": 2026, "mese": 6, "label": "lifestyle", "speso": Decimal("350.00")},
]


class FakeMessages:
    def __init__(self):
        self.chiamata = None

    def create(self, **kwargs):
        self.chiamata = kwargs
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="Le cene sono in aumento.")]
        )


class FakeClient:
    def __init__(self):
        self.messages = FakeMessages()


def test_ritorna_il_testo_del_modello():
    assert genera_sintesi(FakeClient(), RIGHE, STORICO, 2026, 7) == "Le cene sono in aumento."


def test_usa_il_modello_condiviso():
    client = FakeClient()
    genera_sintesi(client, RIGHE, STORICO, 2026, 7)
    assert client.messages.chiamata["model"] == core.MODELLO


def test_il_prompt_contiene_confronto_e_storico():
    client = FakeClient()
    genera_sintesi(client, RIGHE, STORICO, 2026, 7)
    contenuto = client.messages.chiamata["messages"][0]["content"]
    assert "412.50" in contenuto and "300.00" in contenuto
    assert "280.00" in contenuto and "350.00" in contenuto


def test_il_system_vieta_i_consigli():
    client = FakeClient()
    genera_sintesi(client, RIGHE, STORICO, 2026, 7)
    system = client.messages.chiamata["system"].lower()
    assert "descrittiv" in system
    assert "consigli" in system


def test_non_passa_parametri_di_sampling():
    client = FakeClient()
    genera_sintesi(client, RIGHE, STORICO, 2026, 7)
    assert {"temperature", "top_p", "top_k"}.isdisjoint(client.messages.chiamata)


def test_ignora_i_blocchi_non_testuali():
    client = FakeClient()

    def create(**kwargs):
        client.messages.chiamata = kwargs
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text="Testo finale."),
            ]
        )

    client.messages.create = create
    assert genera_sintesi(client, RIGHE, STORICO, 2026, 7) == "Testo finale."
