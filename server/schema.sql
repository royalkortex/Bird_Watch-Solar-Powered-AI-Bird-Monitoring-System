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
    firmware_version TEXT,
    last_seen TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_photos_device_created ON photos (device_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_photos_status_created ON photos (analysis_status, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_photos_bird_created ON photos (is_bird, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_photos_species ON photos (species);
CREATE INDEX IF NOT EXISTS idx_status_device_seen ON device_status (device_id, last_seen DESC);

-- Normalize legacy development data to the original model label.
UPDATE photos
SET species = species_raw
WHERE species_raw IS NOT NULL
  AND BTRIM(species_raw) <> ''
  AND species IS DISTINCT FROM species_raw;

UPDATE photos SET is_new_species = FALSE WHERE is_new_species = TRUE;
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
WHERE p.id = f.id;

-- Schema migration for installations created by earlier development builds
ALTER TABLE device_status ADD COLUMN IF NOT EXISTS firmware_version TEXT;
