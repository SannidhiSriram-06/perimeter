-- ============================================================================
-- Migration 003: Incident Paging Audit Table
-- Records responder paging outcomes ('sent', 'failed', 'skipped') per incident.
-- ============================================================================

CREATE TABLE IF NOT EXISTS incident_pages (
    id SERIAL PRIMARY KEY,
    incident_id UUID NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    user_id VARCHAR(6) NOT NULL,
    role TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('sent', 'failed', 'skipped')),
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_incident_pages_incident_id
    ON incident_pages(incident_id);
