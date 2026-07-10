"""Nucleo puro del sistema: configurazione, tassonomia, modelli, parsing.

Nessun modulo del progetto e' importato qui, e niente in questo file tocca rete,
DB o terminale. E' la radice del grafo delle dipendenze: tutto il resto punta
verso core.py e nulla torna indietro.
"""

from __future__ import annotations

import csv
import hashlib
import os
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv


# =========================== configurazione ============================

@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str
    supabase_dsn: str
    data_dir: Path
    output_dir: Path
    schema_path: Path


def _require(nome: str) -> str:
    valore = os.environ.get(nome, "").strip()
    if not valore:
        raise RuntimeError(f"Variabile d'ambiente mancante o vuota: {nome}")
    return valore


def load_settings() -> Settings:
    root = Path(os.environ.get("BUDGET_ROOT", Path(__file__).resolve().parents[1]))

    # Il .env si cerca nella root dichiarata, non risalendo dalla cwd: altrimenti
    # il file vero del progetto verrebbe letto anche quando BUDGET_ROOT punta
    # altrove. override=False non sovrascrive l'ambiente gia' impostato.
    load_dotenv(root / ".env", override=False)

    data = root / "data"
    output = root / "output"
    for directory in (data, output):
        directory.mkdir(parents=True, exist_ok=True)

    return Settings(
        anthropic_api_key=_require("ANTHROPIC_API_KEY"),
        supabase_dsn=_require("SUPABASE_DIRECT_CONNECTION"),
        data_dir=data,
        output_dir=output,
        schema_path=root / "schema.sql",
    )


# ============================= tassonomia ==============================
#
# Fonte di verita' unica. I CHECK constraint in schema.sql la replicano;
# tests/test_db.py verifica che i due restino allineati.

# label di primo livello -> sottocategorie ammesse (tupla vuota = nessun figlio)
LABELS: dict[str, tuple[str, ...]] = {
    "subscription svago": (),
    "subscription info/lavoro": (),
    "acquisti": ("libri", "shopping", "altro"),
    "lifestyle": ("cene", "colazioni", "vacanze", "eventi"),
    "sport/health": ("palestra", "sport", "esami", "integratori", "dentista"),
    "tasse": (),
}

# Importi fissi: il forecast le riporta invariate dall'ultimo mese, senza media.
SUBSCRIPTION_LABELS: frozenset[str] = frozenset(
    {"subscription svago", "subscription info/lavoro"}
)

# Spese per natura non ricorrenti: escluse dal calcolo della media ponderata,
# altrimenti una vacanza da 1.200 EUR a luglio gonfia la previsione di agosto.
ONE_SHOT_SUBCATEGORIES: frozenset[str] = frozenset(
    {"vacanze", "eventi", "esami", "dentista"}
)

# Label che il codice non puo' prevedere: il forecast le propone a 0 e l'utente
# le inserisce a mano nel passo interattivo (es. tasse note in anticipo).
MANUAL_ONLY_LABELS: frozenset[str] = frozenset({"tasse"})

# Modello Anthropic, punto unico: cambiarlo qui vale per ogni chiamata API.
# Senza date-suffix (i test verificano la costante, non il literal).
MODELLO = "claude-sonnet-5"


def all_labels() -> tuple[str, ...]:
    return tuple(LABELS)


def all_sottocategorie() -> tuple[str, ...]:
    return tuple(sub for figli in LABELS.values() for sub in figli)


def is_valid(label: str, sottocategoria: str | None) -> bool:
    # La sottocategoria e' un raffinamento opzionale: una label con figli e'
    # valida anche da sola (es. "bar rossi" -> lifestyle e basta). Se e'
    # presente, deve pero' appartenere ai figli di quella label; una label
    # senza figli (figli == ()) non ammette nessuna sottocategoria.
    figli = LABELS.get(label)
    if figli is None:
        return False
    if sottocategoria is None:
        return True
    return sottocategoria in figli


# ========================== modelli di dominio =========================

@dataclass(frozen=True)
class Transazione:
    id_transazione: str
    conto_di_esecuzione: str
    data_esecuzione: datetime
    importo: Decimal
    impresa: str
    valuta: str
    label: str | None = None
    sottocategoria: str | None = None

    def etichettata(self, label: str, sottocategoria: str | None) -> "Transazione":
        return replace(self, label=label, sottocategoria=sottocategoria)


@dataclass(frozen=True)
class Pattern:
    """Regola merchant -> label, validata dall'utente ed entrata in libreria."""

    pattern: str
    label: str
    sottocategoria: str | None

    def valida(self) -> "Pattern":
        if not is_valid(self.label, self.sottocategoria):
            raise ValueError(
                f"Coppia non valida: ({self.label!r}, {self.sottocategoria!r})"
            )
        return self


@dataclass(frozen=True)
class RigaConfronto:
    label: str
    previsto: Decimal
    effettivo: Decimal

    @property
    def scarto(self) -> Decimal:
        return self.effettivo - self.previsto


# =================== idempotenza e parser Revolut ======================
#
# Il CSV Revolut non espone un ID transazione, quindi lo costruiamo: hash
# deterministico dei campi identificanti, piu' un contatore di occorrenza che
# distingue due addebiti realmente identici (stesso merchant, stesso importo,
# stesso secondo). Il contatore e' una rete di sicurezza: con Started Date al
# secondo la collisione e' praticamente impossibile, ma il suo fallimento
# significherebbe scartare in silenzio una spesa reale.

# I Type che compaiono nel CSV Revolut. Ogni Type deve stare in uno dei due
# insiemi: uno sconosciuto fa fallire l'import invece di sparire in silenzio.
TIPI_INCLUSI: frozenset[str] = frozenset({"Card Payment", "Card Refund"})
TIPI_ESCLUSI: frozenset[str] = frozenset(
    {"Topup", "Transfer", "Exchange", "Atm", "Fee", "Cashback"}
)

_STATO_AMMESSO = "COMPLETED"
_FORMATO_DATA = "%Y-%m-%d %H:%M:%S"


def _sha256(testo: str) -> str:
    return hashlib.sha256(testo.encode("utf-8")).hexdigest()


def row_fingerprint(
    data_esecuzione: datetime,
    importo: Decimal,
    impresa: str,
    conto: str,
    valuta: str,
) -> str:
    """Hash dei campi identificanti, dopo normalizzazione canonica.

    La normalizzazione non e' cosmetica: se un export scrive -12.5 e il successivo
    -12.50, senza quantize otterremmo due hash diversi per la stessa transazione
    e il duplicato passerebbe.
    """
    parti = [
        data_esecuzione.isoformat(timespec="seconds"),
        f"{importo.quantize(Decimal('0.01'))}",
        impresa.strip().upper(),
        conto.strip().upper(),
        valuta.strip().upper(),
    ]
    return _sha256("|".join(parti))


def assign_ids(fingerprints: Sequence[str]) -> list[str]:
    """Trasforma i fingerprint in ID univoci aggiungendo l'indice di occorrenza."""
    occorrenze: Counter[str] = Counter()
    ids: list[str] = []
    for fp in fingerprints:
        seq = occorrenze[fp]
        occorrenze[fp] += 1
        ids.append(_sha256(f"{fp}|{seq}"))
    return ids


def parse_revolut_csv(path: Path) -> list[Transazione]:
    """Parser del CSV esportato da Revolut.

    Due regole di filtro, entrambe deliberate:

    - Type in TIPI_INCLUSI: la carta e' usata come ricaricabile, quindi Topup,
      Transfer, Exchange e Atm sono movimenti tra tasche dell'utente, non spese.
      I Card Refund invece si importano, con importo positivo: un reso Amazon
      deve abbassare il totale della label shopping.
    - State == COMPLETED: una riga PENDING puo' cambiare importo o timestamp
      quando si completa (ricattura al ristorante, cambio valuta). Importarla
      creerebbe un ID che poi non corrisponde piu' alla riga finale.

    Un Type non previsto solleva: sparire in silenzio da un totale mensile e'
    peggio che fermare l'import.
    """
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        tutte = list(csv.DictReader(handle))

    ignoti = {r["Type"].strip() for r in tutte} - TIPI_INCLUSI - TIPI_ESCLUSI
    if ignoti:
        raise ValueError(
            f"Type sconosciuti in {Path(path).name}: {sorted(ignoti)}. "
            "Aggiungili a TIPI_INCLUSI o TIPI_ESCLUSI in core.py."
        )

    righe = [
        r
        for r in tutte
        if r["Type"].strip() in TIPI_INCLUSI and r["State"].strip() == _STATO_AMMESSO
    ]

    grezze = [
        {
            "conto_di_esecuzione": r["Product"].strip(),
            "data_esecuzione": datetime.strptime(
                r["Started Date"].strip(), _FORMATO_DATA
            ),
            "importo": Decimal(r["Amount"].strip()),
            "impresa": r["Description"].strip(),
            "valuta": r["Currency"].strip(),
        }
        for r in righe
    ]

    fingerprints = [
        row_fingerprint(
            data_esecuzione=g["data_esecuzione"],
            importo=g["importo"],
            impresa=g["impresa"],
            conto=g["conto_di_esecuzione"],
            valuta=g["valuta"],
        )
        for g in grezze
    ]

    return [
        Transazione(id_transazione=id_tx, **grezza)
        for id_tx, grezza in zip(assign_ids(fingerprints), grezze, strict=True)
    ]
