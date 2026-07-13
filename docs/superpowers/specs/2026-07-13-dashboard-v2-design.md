# Design — Dashboard v2 (KPI, torta, sintesi a punti, previsione mese successivo)

> Data: 2026-07-13 · Stato: approvato (mockup + decisioni), in implementazione

## Origine

Wireframe disegnato a mano dall'utente. Layout nuovo, dall'alto in basso:

1. **Fascia di 4 KPI** (al posto della riga di sommario testuale):
   - Budget mensile = totale previsto
   - Speso nel mese = totale effettivo
   - Budget − speso = previsto − effettivo (residuo, negativo se sforato)
   - Incassato − speso = incasso del mese − effettivo (risparmio)
2. **Grafico previsto vs effettivo** a tutta larghezza (invariato).
3. **Dettaglio a due colonne**, entrambe sull'effettivo:
   - torta: % di ogni categoria sul totale speso
   - tabella: previsto e speso per label (la tabella attuale)
4. **Sintesi del mese** a **bullet point** (Claude), importi in grassetto.
5. **Previsto prossimo mese** (nuova sezione): grafico + tabella del forecast del mese successivo.

## Decisioni

- **Incassato**: salvato a DB (tabella dedicata per anno/mese). Se manca per il
  mese analizzato, `analyze_month.py` lo chiede e lo salva; altrimenti lo rilegge.
- **Previsione prossimo mese**: sempre sulla stessa dashboard di consuntivo.

## Portata

### Dati (`schema.sql`, `budget/db.py`)
- Nuova tabella `incasso(anno, mese, importo, PK(anno,mese))` in `schema.sql`.
- `save_incasso(conn, anno, mese, importo)` (upsert) e `get_incasso(conn, anno, mese) -> Decimal | None`.

### Rendering (`budget/render.py`, `dashboard.html.j2`)
- Firma nuova: `render_dashboard(righe, anno, mese, sintesi, incasso, forecast_prossimo, output_dir)`.
- KPI calcolati nel render dai totali di `righe` + `incasso`.
- Torta: dati `% effettivo per label` iniettati come JSON, Chart.js `doughnut`.
- Layout dettaglio a due colonne (torta | tabella).
- Sintesi: convertire il markdown minimo di Claude (paragrafo introduttivo,
  righe `- ...`, `**grassetto**`) in HTML (`<ul><li>`, `<strong>`). Piccolo
  convertitore in `render.py`, testato — niente nuova dipendenza.
- Nuova sezione "Previsto prossimo mese": grafico a barre (una serie) + tabella
  da `forecast_prossimo`.

### Orchestrazione (`scripts/analyze_month.py`)
- Calcola il forecast del mese successivo: `storico_per_label(mese+1, n_mesi=4,
  escludi_one_shot=True)` → `genera_forecast`.
- Ottiene l'incasso: `get_incasso`; se `None`, lo chiede a terminale e `save_incasso`.
- Passa `incasso` e `forecast_prossimo` a `render_dashboard`.

## Invarianti preservate
- Aggregazioni in SQL (l'incasso e' un semplice upsert per mese, coerente con `budget`).
- Torta e KPI derivano da `righe`, gia' compattate dal DB; nessuna aggregazione in pandas.
- Chart.js resta via CDN; la tabella resta (relief rule) anche per la torta.

## Fuori scope
- Grafici interattivi avanzati, export, storicizzazione dei KPI.
