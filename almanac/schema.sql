PRAGMA foreign_keys = ON;

CREATE TABLE fact (
  id TEXT PRIMARY KEY,
  svn TEXT NOT NULL,
  kind TEXT NOT NULL,
  value TEXT NOT NULL,
  valid_from TEXT,
  source TEXT NOT NULL,
  reference TEXT NOT NULL,
  seen_at TEXT NOT NULL,
  written_by TEXT NOT NULL
);

CREATE TABLE decision (
  svn TEXT NOT NULL,
  kind TEXT NOT NULL,
  fact_id TEXT NOT NULL,
  rule TEXT NOT NULL,
  beat TEXT NOT NULL DEFAULT '',
  decided_at TEXT NOT NULL,
  FOREIGN KEY (fact_id) REFERENCES fact(id)
);

CREATE TABLE retraction (
  fact_id TEXT NOT NULL,
  reason TEXT NOT NULL,
  at TEXT NOT NULL,
  by TEXT NOT NULL,
  FOREIGN KEY (fact_id) REFERENCES fact(id)
);

CREATE TABLE run (
  id TEXT PRIMARY KEY,
  job TEXT NOT NULL,
  started TEXT NOT NULL,
  finished TEXT NOT NULL,
  result TEXT NOT NULL
);
