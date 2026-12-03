-- ============================================================================
-- Migration 004: Service skills (used to score responders) and the telemetry
-- source of each incident (so mock data is visible).
-- ============================================================================

ALTER TABLE services ADD COLUMN IF NOT EXISTS skills TEXT[] NOT NULL DEFAULT '{}';
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS telemetry_source VARCHAR(10);

-- Skills for the demo services. Services that already have skills are left alone.
UPDATE services AS s SET skills = v.skills
  FROM (VALUES
    ('frontend-proxy', ARRAY['kubernetes', 'networking', 'opentelemetry']),
    ('checkout-service', ARRAY['python', 'fastapi', 'postgresql', 'payments']),
    ('payment-gateway', ARRAY['go', 'distributed-systems', 'payments']),
    ('bank-network', ARRAY['go', 'networking', 'security', 'payments']),
    ('inventory-service', ARRAY['postgresql', 'python', 'grpc']),
    ('recommendation-engine', ARRAY['python', 'machine-learning'])
  ) AS v(id, skills)
 WHERE s.id = v.id AND s.skills = '{}';
