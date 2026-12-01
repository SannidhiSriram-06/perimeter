-- ============================================================================
-- Migration 002: Alert De-duplication and Lifecycle Timestamps
-- Adds fingerprint, resolved_at, and drafted_at columns to incidents, plus a
-- partial unique index so repeat firing alerts reuse the same open incident.
-- ============================================================================

ALTER TABLE incidents ADD COLUMN IF NOT EXISTS fingerprint VARCHAR(255);
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS drafted_at TIMESTAMPTZ;

CREATE UNIQUE INDEX IF NOT EXISTS idx_incidents_open_fingerprint
    ON incidents(fingerprint)
    WHERE resolved_at IS NULL;
