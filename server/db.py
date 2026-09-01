from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

import psycopg2
from psycopg2.extras import RealDictCursor

LOCAL_TZ = ZoneInfo("Europe/Amsterdam")


def local_now_naive():
    return datetime.now(LOCAL_TZ).replace(tzinfo=None)


def connect(config, dict_cursor=True, connect_timeout=5):
    db = config["database"]
    kwargs = dict(
        host=db["host"],
        port=int(db["port"]),
        dbname=db["name"],
        user=db["user"],
        password=db["password"],
        connect_timeout=connect_timeout,
    )
    if dict_cursor:
        kwargs["cursor_factory"] = RealDictCursor
    return psycopg2.connect(**kwargs)


@contextmanager
def connection(config, dict_cursor=True):
    conn = connect(config, dict_cursor=dict_cursor)
    try:
        yield conn
    finally:
        conn.close()


SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    first_seen TIMESTAMP NOT NULL DEFAULT NOW(),
    last_seen TIMESTAMP NOT NULL DEFAULT NOW(),
    last_ip TEXT NULL
);

CREATE TABLE IF NOT EXISTS photos (
    id BIGSERIAL PRIMARY KEY,
    device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    filepath TEXT NOT NULL,
    file_size BIGINT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    analyzed_at TIMESTAMP NULL,
    analysis_status TEXT NOT NULL DEFAULT 'pending',
    is_bird BOOLEAN NULL,
    species TEXT NULL,
    species_raw TEXT NULL,
    confidence DOUBLE PRECISION NULL,
    top3_predictions JSONB NULL,
    detected_objects JSONB NULL,
    notes TEXT NULL,
    is_new_species BOOLEAN NOT NULL DEFAULT FALSE,
    battery_voltage DOUBLE PRECISION NULL,
    battery_percent INTEGER NULL,
    battery_current_ma DOUBLE PRECISION NULL,
    battery_power_mw DOUBLE PRECISION NULL,
    charge_state TEXT NULL
);

CREATE TABLE IF NOT EXISTS device_status (
    id BIGSERIAL PRIMARY KEY,
    device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
    power_mode TEXT,
    battery_voltage DOUBLE PRECISION,
    battery_percent INTEGER,
    battery_current_ma DOUBLE PRECISION,
    battery_power_mw DOUBLE PRECISION,
    charge_state TEXT,
    rssi INTEGER,
    esp_temp_c DOUBLE PRECISION,
    wake_reason TEXT,
    last_seen TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_photos_device_created ON photos (device_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_photos_status_created ON photos (analysis_status, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_photos_bird_created ON photos (is_bird, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_photos_species ON photos (species);
CREATE INDEX IF NOT EXISTS idx_status_device_seen ON device_status (device_id, last_seen DESC);
"""


def initialize_schema(config):
    conn = connect(config, dict_cursor=False)
    try:
        with conn.cursor() as cur:
            cur.execute(SCHEMA_SQL)
            # Birdwatch stores the model label directly in `species`.
            # Earlier development builds could store a translated label while keeping
            # the original model label in `species_raw`. Restore the original label
            # where possible so archive entries consistently use the model language.
            cur.execute("""
                UPDATE photos
                SET species = species_raw
                WHERE species_raw IS NOT NULL
                  AND BTRIM(species_raw) <> ''
                  AND species IS DISTINCT FROM species_raw
            """)
            # Rebuild the first-seen flag after the species-label migration.
            cur.execute("UPDATE photos SET is_new_species = FALSE WHERE is_new_species = TRUE")
            cur.execute("""
                WITH first_seen AS (
                    SELECT DISTINCT ON (device_id, species) id
                    FROM photos
                    WHERE analysis_status='done'
                      AND is_bird=TRUE
                      AND species IS NOT NULL
                      AND BTRIM(species) <> ''
                      AND LOWER(species) <> 'unknown'
                    ORDER BY device_id, species, id ASC
                )
                UPDATE photos p
                SET is_new_species = TRUE
                FROM first_seen f
                WHERE p.id = f.id
            """)
        conn.commit()
    finally:
        conn.close()


def test_connection(config):
    conn = connect(config, dict_cursor=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT version();")
            return cur.fetchone()[0]
    finally:
        conn.close()
