-- Schema completo del database, riallineante: eseguirlo e' sempre sicuro.
--
-- I CREATE TABLE usano IF NOT EXISTS e scattano solo alla prima esecuzione.
-- I CHECK sulle label vivono invece FUORI dai CREATE, come DROP + ADD in coda:
-- cosi' riapplicare lo schema li ricrea sempre, e una label aggiunta qui
-- arriva anche a un DB gia' inizializzato. Senza questo, IF NOT EXISTS
-- salterebbe la tabella esistente e il CHECK resterebbe quello vecchio.
--
-- Le liste di label replicano core.LABELS: tests/test_db.py verifica che
-- restino allineate. Aggiungere una label = modificare core.LABELS e ogni
-- lista qui sotto, poi riapplicare lo schema.

CREATE TABLE IF NOT EXISTS transazioni (
    id_transazione      TEXT PRIMARY KEY,
    conto_di_esecuzione TEXT          NOT NULL,
    data_esecuzione     TIMESTAMP     NOT NULL,
    importo             NUMERIC(10,2) NOT NULL,
    impresa             TEXT          NOT NULL,
    valuta              TEXT          NOT NULL,
    label               TEXT          NOT NULL,
    sottocategoria      TEXT
);

CREATE INDEX IF NOT EXISTS idx_transazioni_data
    ON transazioni (data_esecuzione);

CREATE TABLE IF NOT EXISTS budget (
    anno    SMALLINT      NOT NULL,
    mese    SMALLINT      NOT NULL CHECK (mese BETWEEN 1 AND 12),
    label   TEXT          NOT NULL,
    importo NUMERIC(10,2) NOT NULL,
    PRIMARY KEY (anno, mese, label)
);

CREATE TABLE IF NOT EXISTS merchant_pattern (
    pattern        TEXT PRIMARY KEY,
    label          TEXT NOT NULL,
    sottocategoria TEXT,
    creato_il      TIMESTAMP NOT NULL DEFAULT now()
);

-- Incasso del mese, fornito dall'utente: alimenta il KPI "incassato - speso".
CREATE TABLE IF NOT EXISTS incasso (
    anno    SMALLINT      NOT NULL,
    mese    SMALLINT      NOT NULL CHECK (mese BETWEEN 1 AND 12),
    importo NUMERIC(10,2) NOT NULL,
    PRIMARY KEY (anno, mese)
);

-- ------------------- CHECK riallineati a ogni esecuzione -------------------

ALTER TABLE transazioni DROP CONSTRAINT IF EXISTS label_valida;
ALTER TABLE transazioni ADD CONSTRAINT label_valida CHECK (label IN (
    'subscription svago',
    'subscription info/lavoro',
    'acquisti',
    'lifestyle',
    'sport/health',
    'tasse'
));

ALTER TABLE transazioni DROP CONSTRAINT IF EXISTS sottocategoria_valida;
ALTER TABLE transazioni ADD CONSTRAINT sottocategoria_valida CHECK (
    sottocategoria IS NULL OR sottocategoria IN (
        'libri', 'shopping', 'altro',
        'cene', 'colazioni', 'vacanze', 'eventi',
        'palestra', 'sport', 'esami', 'integratori', 'dentista'
    )
);

ALTER TABLE budget DROP CONSTRAINT IF EXISTS budget_label_valida;
ALTER TABLE budget ADD CONSTRAINT budget_label_valida CHECK (label IN (
    'subscription svago',
    'subscription info/lavoro',
    'acquisti',
    'lifestyle',
    'sport/health',
    'tasse'
));

ALTER TABLE merchant_pattern DROP CONSTRAINT IF EXISTS pattern_label_valida;
ALTER TABLE merchant_pattern ADD CONSTRAINT pattern_label_valida CHECK (label IN (
    'subscription svago',
    'subscription info/lavoro',
    'acquisti',
    'lifestyle',
    'sport/health',
    'tasse'
));
