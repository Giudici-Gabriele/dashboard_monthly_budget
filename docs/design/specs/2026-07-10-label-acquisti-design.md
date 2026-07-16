# Design — Label `acquisti` al posto di `shopping` e `libri/studio`

> Data: 2026-07-10 · Stato: approvato, in implementazione

## Problema

Il modello etichettatura ibrida assume **un merchant → una label**. Amazon rompe
l'assunzione: nel CSV di giugno compare 10 volte e per l'utente è "di solito
libri, ma va visto transazione per transazione". Il CSV Revolut non porta il
dettaglio del prodotto, quindi nessuna automazione può distinguere un libro da
altro: la scelta è per sua natura umana e per-transazione. Salvare un pattern
`amazon → libri/studio` etichetterebbe in automatico (e in silenzio) tutte le
altre 9 righe Amazon, oltre ad agganciare per sottostringa "Amazon Prime".

## Decisione

Ridisegnare la tassonomia invece di aggiungere un meccanismo "non salvare
pattern". Sfruttando le sottocategorie ora opzionali:

- **Rimuovere** le label di primo livello `shopping` e `libri/studio`.
- **Aggiungere** la label `acquisti` con sottocategorie `libri`, `shopping`,
  `altro`.
- Amazon diventa un **pattern unico** `amazon → acquisti` (senza sottocategoria):
  tutte le righe etichettate insieme, nessuna domanda per-transazione.

La distinzione libri/shopping/altro è deferita: sarà assegnata a fine mese
quando/se Revolut esporterà nel CSV le note/classificazioni dell'utente (design
separato, fuori scope qui).

Per questo mese e per i mesi passati, `acquisti` resta **senza sottocategoria**.

## Portata della modifica

| Punto | Cambio |
|---|---|
| `budget/core.py` — `LABELS` | via `shopping`, `libri/studio`; dentro `acquisti: (libri, shopping, altro)` al loro posto |
| Insiemi speciali | nessuno: `acquisti` è ricorrente, nessuna sua sottocategoria è one-shot → entra normale nella media del forecast |
| `schema.sql` | 3 liste-label dei CHECK (transazioni, budget, merchant_pattern): via `shopping`/`libri/studio`, dentro `acquisti`. Lista sottocategorie: dentro `libri`, `shopping`, `altro`. Riapplicare (schema riallineante) |
| DB dati | `DELETE FROM merchant_pattern` (svuota i 2 pattern esistenti, incluso il "si" errato). 0 transazioni presenti |
| Test | `test_core.py`, `test_labeling.py`, `test_db.py`: sostituire la label-campione `shopping`/`libri/studio` con una label valida nella nuova tassonomia, preservando l'intento di ogni test |
| Docs | README §5 (tabella tassonomia); definizione tassonomia nel piano |

## Invarianti preservate

- `core.LABELS` resta la fonte di verità unica; i CHECK di `schema.sql` la
  replicano; `tests/test_db.py` verifica l'allineamento su tutte e tre le tabelle.
- Sottocategorie opzionali: `acquisti` è valida anche da sola.
- Nessun cambio allo schema oltre alle liste CHECK; nessuna migrazione (lo schema
  è riallineante).

## Verifica

1. TDD: aggiornare i test all'atteso nuovo (RED), poi cambiare `core.LABELS` (GREEN).
2. Riapplicare `schema.sql` e svuotare `merchant_pattern` sul DB reale.
3. Suite completa verde.
4. Re-import del CSV di giugno: Amazon → `acquisti` come pattern unico.

## Fuori scope

Classificazione delle sottocategorie di `acquisti` tramite note/classificazioni
Revolut esportate nel CSV. Da progettare a parte quando si sa se Revolut le
espone nell'estratto conto.
