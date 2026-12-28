-- The news engine's own record: one row for each time a model was asked to read a news item, failed attempts included.
-- Only the news engine writes it. Others get the answer of the readings that passed (GET /v1/news-readings); which model
-- gave it, what it cost and how it did stay in this table, read with the export token alone.
-- Apply this BEFORE the code that exports it is merged: the nightly export asks for every table by name.
CREATE TABLE news_reading (
    id                   INTEGER PRIMARY KEY,
    run_id               INTEGER NOT NULL REFERENCES run (id),
    item_address         TEXT NOT NULL CHECK (length(item_address) BETWEEN 1 AND 2000),
    text_sha256          TEXT NOT NULL CHECK (length(text_sha256) = 64 AND text_sha256 NOT GLOB '*[^0-9a-f]*'),   -- of the title and text read
    -- The answer; every column is NULL when the attempt failed. The words are copied from the item, letter for letter.
    constellation        TEXT CHECK (constellation IN ('GPS', 'Galileo', 'GLONASS', 'BeiDou', 'BeiDou-2', 'BeiDou-3', 'NavIC', 'QZSS', 'none')),
    constellation_words  TEXT CHECK (length(constellation_words) BETWEEN 1 AND 200),
    kind                 TEXT CHECK (kind IN ('launch happened', 'launch planned', 'satellite status', 'other')),
    kind_words           TEXT CHECK (length(kind_words) BETWEEN 1 AND 200),
    news_group           TEXT CHECK (news_group IN ('affects service now', 'changes the constellation', 'plans and policy', 'background', 'not about satellite navigation')),
    item_use             TEXT CHECK (item_use IN ('page', 'context', 'ignored')),   -- context: not on the News page, kept for another engine
    rocket               TEXT CHECK (length(rocket) BETWEEN 1 AND 200),
    satellites           TEXT CHECK (length(satellites) BETWEEN 1 AND 200),
    -- How it went. held: the item's text gives orders, so it waits for a person. failed: no answer came back.
    outcome              TEXT NOT NULL CHECK (outcome IN ('passed', 'turned down', 'held', 'failed')),
    reason               TEXT CHECK (length(reason) BETWEEN 1 AND 200),
    model                TEXT NOT NULL CHECK (length(model) BETWEEN 1 AND 100),
    prompt_version       TEXT NOT NULL CHECK (length(prompt_version) BETWEEN 1 AND 100),
    -- What the provider's answer says was used, over every question asked about the item in this attempt.
    tokens_in            INTEGER CHECK (typeof(tokens_in) IN ('integer', 'null') AND (tokens_in IS NULL OR tokens_in >= 0)),
    tokens_cached        INTEGER CHECK (typeof(tokens_cached) IN ('integer', 'null') AND (tokens_cached IS NULL OR tokens_cached BETWEEN 0 AND coalesce(tokens_in, -1))),   -- the part of tokens_in at the cached price
    tokens_out           INTEGER CHECK (typeof(tokens_out) IN ('integer', 'null') AND (tokens_out IS NULL OR tokens_out >= 0)),
    cost_usd             REAL CHECK (typeof(cost_usd) IN ('real', 'null') AND (cost_usd IS NULL OR cost_usd BETWEEN 0 AND 1000)),   -- at the price of that day
    duration_ms          INTEGER NOT NULL CHECK (typeof(duration_ms) = 'integer' AND duration_ms >= 0),
    rules_answer         TEXT CHECK (rules_answer IS NULL OR (json_valid(rules_answer) AND length(rules_answer) <= 500)),   -- what the keyword rules said of the same text
    read_at              TEXT NOT NULL CHECK (read_at IS strftime('%Y-%m-%dT%H:%M:%SZ', read_at, '+0 seconds')),
    CHECK ((outcome = 'passed') = (reason IS NULL)),
    CHECK (CASE WHEN outcome = 'failed'
        THEN coalesce(constellation, constellation_words, kind, kind_words, news_group, item_use, rocket, satellites) IS NULL
        ELSE constellation IS NOT NULL AND kind IS NOT NULL AND news_group IS NOT NULL AND item_use IS NOT NULL
            AND tokens_in IS NOT NULL AND tokens_cached IS NOT NULL AND tokens_out IS NOT NULL AND cost_usd IS NOT NULL END)
);
-- One answer for each text, model and prompt. A failed attempt may be tried again.
CREATE UNIQUE INDEX news_reading_answer ON news_reading (item_address, text_sha256, model, prompt_version) WHERE outcome <> 'failed';
-- The public read: only what passed, in order, however many other rows lie between.
CREATE INDEX news_reading_passed ON news_reading (id) WHERE outcome = 'passed';

-- Append only, and no key taken twice even by INSERT OR REPLACE, as 0001 explains.
CREATE TRIGGER news_reading_no_replace_0 BEFORE INSERT ON news_reading
WHEN EXISTS (SELECT 1 FROM news_reading WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'news_reading: that id exists'); END;
CREATE TRIGGER news_reading_no_replace_1 BEFORE INSERT ON news_reading
WHEN NEW.outcome <> 'failed' AND EXISTS (SELECT 1 FROM news_reading WHERE item_address = NEW.item_address AND text_sha256 = NEW.text_sha256
    AND model = NEW.model AND prompt_version = NEW.prompt_version AND outcome <> 'failed')
BEGIN SELECT RAISE(ABORT, 'news_reading: that text has an answer by this model and prompt'); END;
CREATE TRIGGER news_reading_no_update BEFORE UPDATE ON news_reading BEGIN SELECT RAISE(ABORT, 'append-only: news_reading'); END;
CREATE TRIGGER news_reading_no_delete BEFORE DELETE ON news_reading BEGIN SELECT RAISE(ABORT, 'append-only: news_reading'); END;
