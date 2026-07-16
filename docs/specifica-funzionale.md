# Specifica funzionale — Dashboard Budget Personale

> Documento di riferimento del progetto. Fonte di verità per la creazione del sistema: chiunque lo legga deve poter procedere all'implementazione senza aver partecipato alla discussione.
>
> Per una panoramica del progetto e le istruzioni d'uso, vedi il [README](../README.md).

---

## 1. Sintesi dell'idea

Sistema personale di gestione del budget mensile composto da: un database PostgreSQL su Supabase, script Python eseguiti localmente da terminale, e una dashboard HTML generata con grafici e una sintesi narrativa prodotta da Claude. Il flusso parte dai CSV esportati da Revolut, li etichetta automaticamente (regole locali + API Anthropic per i casi nuovi, con validazione umana), carica le transazioni a DB, genera un budget previsionale con media ponderata sugli ultimi mesi, e produce ogni mese un'analisi previsto-vs-effettivo.

## 2. Problema e motivazioni

Il sistema attuale (Google Sheets alimentato manualmente dai CSV Revolut) viene **sostituito integralmente** per due ragioni:

1. **Automazione insufficiente** — troppo lavoro manuale ricorrente (import, categorizzazione, calcoli).
2. **Valore formativo professionale** — costruire l'architettura (DB gestito, API, pipeline dati, aggregazioni SQL, business logic in Python) allena competenze direttamente spendibili in ambito lavorativo.

Entrambi gli obiettivi guidano le scelte tecniche: dove possibile si preferisce il pattern "da lavoro vero" (es. Supabase invece di SQLite) purché non gonfi la v1.

## 3. Stato attuale

- Budget gestito su Google Sheets con import CSV Revolut manuale: verrà dismesso.
- Nessun codice esistente: progetto greenfield.
- Fonte dati unica: **Revolut** (carta principale). Il CSV viene scaricato manualmente e depositato in una cartella dedicata; lo script lo preleva da lì.
- Amex è attiva ma **fuori scope** per la v1 (vedi §10).

## 4. Architettura generale

Tre livelli con responsabilità nette:

| Livello | Tecnologia | Responsabilità |
|---|---|---|
| Dati | PostgreSQL su **Supabase (piano free)** | Persistenza; **estrazioni e calcoli dei totali in SQL** (GROUP BY, JOIN, somme per label/mese) |
| Logica | **Python** (script da terminale) | Parsing CSV, etichettatura, **forecast con pandas**, orchestrazione, chiamate API Anthropic |
| Presentazione | **HTML statico generato** con grafici | Dashboard mensile + sintesi narrativa |

Principio di ripartizione deciso: **SQL per estrazioni e totali, Python/pandas per il forecast** e la logica di business più sofisticata. Il DB fa il lavoro di aggregazione grezza; Python riceve risultati già compatti e applica pesi, confronti e generazione budget.

Accesso al DB: connessione adeguata a query SQL vere (aggregazioni, JOIN) — connessione Postgres diretta o client Supabase, purché le aggregazioni restino eseguite lato DB.

Tutte le interazioni utente della v1 avvengono **da terminale** (input interattivo negli script). L'evoluzione web è rimandata (vedi §10).

## 5. Schema dati

Tre tabelle principali (naming indicativo, da definire in implementazione):

### `transazioni`
| Campo | Note |
|---|---|
| id_revolut | ID univoco della transazione da Revolut — **chiave di idempotenza** (vedi sotto) |
| conto_di_esecuzione | Conto/carta di provenienza |
| data_esecuzione | Data della transazione |
| importo | |
| impresa | Merchant/controparte come da CSV |
| label | Categoria di primo livello (obbligatoria) |
| sottocategoria | **Nullable** — raffinamento opzionale delle label con figli (es. "bar rossi" può restare `lifestyle` senza sottocategoria); le label senza figli non l'ammettono |

### `budget`
| Campo | Note |
|---|---|
| label | |
| importo | Importo previsto per la label |
| mese / anno di riferimento | Periodo = **mese di calendario** (dal 1° all'ultimo giorno del mese) |

### `analisi_mesi` (da valutare)
Tabella opzionale per storicizzare i risultati dei confronti mensili (anno, mese, risultati). Nel piano originale segnata "da valutare": si può partire senza e aggiungerla se ricalcolare ogni volta risulta scomodo.

**Idempotenza / duplicati**: l'ID univoco della transazione Revolut previene inserimenti doppi in caso di re-import o export sovrapposti. ⚠️ *Punto da riverificare in implementazione: confermare che il CSV Revolut esponga effettivamente un ID stabile e univoco per riga.*

### Tassonomia label (lista canonica v1)

| Label (1° livello) | Sottocategorie |
|---|---|
| subscription svago | — |
| subscription info/lavoro | — |
| acquisti | libri, shopping, altro |
| lifestyle | cene, colazioni, vacanze, eventi |
| sport/health | palestra, sport, esami, integratori, dentista |
| tasse | — |

La lista è **estendibile**: le label devono vivere in un punto unico (tabella dedicata o costante condivisa) così che aggiungerne una non richieda modifiche sparse nel codice.

## 6. Flusso 1 — Import ed etichettatura

1. L'utente scarica il CSV Revolut e lo deposita nella cartella dedicata.
2. Lo script apre il CSV e lo normalizza. Il parser è specifico Revolut, ma la normalizzazione è progettata perché aggiungere una seconda fonte (es. Amex) domani significhi **aggiungere un parser**, non rifattorizzare.
3. **Etichettatura ibrida** per ogni transazione:
   - Primo filtro: **libreria locale di pattern** merchant→label (es. contiene "zalando" → shopping, contiene "netflix" → subscription svago). Il matching è **per sottostringa/pattern**, non per uguaglianza esatta, perché i merchant nei CSV arrivano "sporchi" (`PAYPAL *NETFLIX`, `NETFLIX.COM AMSTERDAM`).
   - Solo i merchant **non riconosciuti** vengono inviati all'**API Anthropic**, con la tassonomia canonica nel prompt; Claude propone label (e sottocategoria dove applicabile).
4. **Human-in-the-loop interattivo**: per ogni proposta di Claude lo script si ferma e chiede conferma/correzione a terminale. Solo le regole validate entrano nella libreria di pattern. Razionale: evitare che un'etichetta sbagliata si cristallizzi e si propaghi in silenzio; il volume di merchant nuovi è basso (pochi al mese), quindi l'interattività non pesa.
5. Caricamento a DB delle transazioni etichettate (con controllo idempotenza su id_revolut).

La libreria di pattern crescerà lentamente e in fretta intercetterà la quasi totalità delle transazioni → costo API prossimo a zero a regime.

## 7. Flusso 2 — Analisi mensile e dashboard

1. Lo script seleziona il mese corrente o chiede il mese all'utente.
2. **Estrazione da DB in SQL**: transazioni del mese e budget del mese.
3. **Calcoli in SQL**: somma per label → totale per label → totale del mese.
4. **Confronto**: totale previsto vs totale effettivo; per ogni label, previsto vs effettivo.
5. Output: **HTML con grafici**.
6. (Da valutare) salvataggio dei risultati su `analisi_mesi`.

## 8. Flusso 3 — Generazione budget (forecast)

1. **Estrazione** ultimi 4 mesi di transazioni, se presenti.
2. **Subscription**: le label subscription restano invariate (importi fissi).
3. **Non-subscription**: **media ponderata in Python/pandas** che pesa maggiormente i mesi recenti. Ordine dei pesi: mese -1 > -2 > -3 > -4, dove -1 è l'ultimo mese chiuso. **I valori numerici dei pesi non sono fissati**: si parte con una prima taratura e si aggiustano mese per mese confrontando forecast e consuntivo, finché la previsione non converge.
4. **Esclusione one-shot (v1, per sottocategoria)**: dal calcolo della media sono escluse le sottocategorie per natura non ricorrenti, che altrimenti inquinerebbero il forecast (una vacanza da 1.200€ a luglio non deve gonfiare la previsione di agosto). Escluse: **vacanze, eventi, esami, dentista**. Incluse: cene, colazioni, palestra, sport, integratori e le label di primo livello ricorrenti.
5. **Human-in-the-loop**: lo script chiede all'utente se ci sono spese già preventivate che il codice non può prevedere (es. tasse note in anticipo — le tasse rientrano tipicamente qui, non nella media) → eventuali modifiche manuali alle voci proposte.
6. Salvataggio del budget a DB.
7. Output: **HTML del budget**.

Lancio: manuale, a inizio mese.

## 9. Flusso 4 — Sintesi narrativa (Claude)

1. Prende l'analisi del mese (Flusso 2).
2. Passa a Claude via API: il **confronto previsto-vs-effettivo del mese corrente** più **i totali per label dei mesi precedenti**, così la sintesi può cogliere i trend ("cene in aumento per il terzo mese di fila") e non solo la fotografia del mese.
3. Claude produce un **commento narrativo** — descrittivo, non prescrittivo: racconta dove si è rientrati nel budget, dove si è sforato, cosa spicca. Niente consigli o alert.
4. La sintesi viene **aggiunta all'HTML della dashboard**.

## 10. Fuori scope v1 (evoluzioni tracciate)

- **Fonti dati aggiuntive** (Amex, conto bancario): il design della normalizzazione le prevede; serviranno solo nuovi parser.
- **Interfaccia web**: la v1 è terminale + HTML statico. Evoluzione naturale: piccola web app locale con **FastAPI** (coerente con lo stack Bidster e con gli obiettivi professionali) con form che parlano col DB. La separazione logica/presentazione della v1 rende il passaggio additivo, non una riscrittura.
- **Flag one-shot per singola transazione**: la v1 esclude per sottocategoria; l'evoluzione è una colonna booleana `one_shot` per override fine sul singolo movimento (approccio ibrido: default per sottocategoria + override manuale).
- **Tabella `analisi_mesi`**: storicizzazione dei confronti, da attivare se utile.
- **Tuning automatico dei pesi del forecast**: per ora taratura manuale iterativa.

## 11. Configurazione e segreti

- File **`.env`** nella cartella del progetto (mai committato) con: API key Anthropic, credenziali/connection string Supabase.

## 12. Criteri di successo

1. Il ciclo mensile completo (scarico CSV → etichettatura → DB → budget → dashboard con sintesi) si chiude in un'unica sessione da terminale con poche conferme interattive.
2. Nessuna transazione duplicata anche re-importando lo stesso CSV.
3. A regime, la quasi totalità delle transazioni è etichettata dalla libreria locale senza chiamate API.
4. Il forecast converge progressivamente verso i consuntivi grazie alla taratura mese per mese dei pesi.
5. Il Google Sheets attuale può essere dismesso senza perdita di funzionalità.
