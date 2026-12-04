CREATE TABLE IF NOT EXISTS feeds (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    source_url  TEXT NOT NULL,
    classes     TEXT[] NOT NULL DEFAULT '{}',   -- empty = everything
    target_fps  INTEGER NOT NULL DEFAULT 10 CHECK (target_fps BETWEEN 1 AND 60),
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One row per feed, aggregation window and class. The primary key makes
-- ingest idempotent: a redelivered stream message inserts nothing.
CREATE TABLE IF NOT EXISTS detection_counts (
    feed_id      TEXT NOT NULL REFERENCES feeds(id) ON DELETE CASCADE,
    window_start TIMESTAMPTZ NOT NULL,
    window_end   TIMESTAMPTZ NOT NULL,
    label        TEXT NOT NULL,
    peak         INTEGER NOT NULL,
    mean         REAL NOT NULL,
    entered      INTEGER NOT NULL,
    PRIMARY KEY (feed_id, window_start, label)
);
CREATE INDEX IF NOT EXISTS detection_counts_feed_end ON detection_counts (feed_id, window_end DESC);

CREATE TABLE IF NOT EXISTS feed_health (
    feed_id      TEXT NOT NULL REFERENCES feeds(id) ON DELETE CASCADE,
    window_start TIMESTAMPTZ NOT NULL,
    window_end   TIMESTAMPTZ NOT NULL,
    worker_id    TEXT NOT NULL,
    frames       INTEGER NOT NULL,
    dropped      INTEGER NOT NULL,
    fps          REAL NOT NULL,
    latency_ms   REAL NOT NULL,
    PRIMARY KEY (feed_id, window_start)
);
CREATE INDEX IF NOT EXISTS feed_health_end ON feed_health (window_end DESC);
