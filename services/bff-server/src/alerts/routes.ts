import { createHash, timingSafeEqual } from 'node:crypto';
import express, { NextFunction, Request, Response, Router } from 'express';
import { Pool } from 'pg';
import { engineHeaders } from '../engine';
import { unauthorized, wrap } from '../http';
import { pageResponders, PagingOptions } from '../paging/page';

const MAX_ALERTS_PER_REQUEST = 100;
const ENGINE_TIMEOUT_MS = 5000;
// One model call plus fact-checking; Groq answers in a few seconds, so this only guards against a hung request.
const DRAFT_TIMEOUT_MS = 60_000;

interface Alert {
  status?: unknown;
  labels?: { alertname?: unknown; service?: unknown };
  fingerprint?: unknown;
}

const text = (value: unknown, fallback: string): string =>
  typeof value === 'string' && value ? value.slice(0, 100) : fallback;

const sha256 = (value: string) => createHash('sha256').update(value).digest();

/** Alertmanager sends a fingerprint per label set. Hand-made alerts without one are identified by their labels. */
const fingerprintOf = ({ fingerprint, labels }: Alert) =>
  text(fingerprint, sha256(JSON.stringify(Object.entries(labels ?? {}).sort(([a], [b]) => a.localeCompare(b)))).toString('hex'));

type Source = 'live' | 'request' | 'mock';
interface Correlation {
  impacted_services: string[];
  telemetry_source?: Source;
}

/** Accepts only requests that carry `Authorization: Bearer <secret>`. Alertmanager sends it from its http_config. */
function requireWebhookSecret(secret: string) {
  const expected = sha256(secret);
  return (req: Request, res: Response, next: NextFunction) => {
    const header = req.headers.authorization ?? '';
    const given = header.startsWith('Bearer ') ? header.slice(7) : '';
    // Hashing first gives both sides the same length, which timingSafeEqual requires.
    return timingSafeEqual(sha256(given), expected) ? next() : unauthorized(res);
  };
}

/** Asks the correlation engine for the blast radius. Returns null when the engine cannot answer. */
async function correlate(engineUrl: string, service: string, engineToken?: string): Promise<Correlation | null> {
  try {
    const res = await fetch(`${engineUrl}/correlate`, {
      method: 'POST',
      headers: engineHeaders(engineToken),
      // 'both' covers callees (possible causes) and callers (who is hurt), which is what responders and the router need.
      body: JSON.stringify({ service, direction: 'both' }),
      signal: AbortSignal.timeout(ENGINE_TIMEOUT_MS),
    });
    if (!res.ok) throw new Error(`engine answered ${res.status}`);
    return (await res.json()) as Correlation;
  } catch (err) {
    console.error('Correlation failed:', (err as Error).message);
    return null;
  }
}

interface DraftReply {
  status?: string;
  draft?: unknown;
  validation?: unknown;
  error?: string | null;
  telemetry_source?: Source;
}

/**
 * Asks the engine for a root-cause draft and saves it on the incident. Runs after the webhook has answered, so a slow
 * or missing model never delays or loses an alert. `ok` and `flagged` drafts are saved; anything else leaves
 * root_cause_draft empty and is logged.
 */
async function saveDraft(pool: Pool, engineUrl: string, { id: incidentId, alertname, service }: Incident, engineToken?: string) {
  try {
    const res = await fetch(`${engineUrl}/draft`, {
      method: 'POST',
      headers: engineHeaders(engineToken),
      body: JSON.stringify({ incident_id: incidentId, alertname, service, fired_at: new Date().toISOString() }),
      signal: AbortSignal.timeout(DRAFT_TIMEOUT_MS),
    });
    if (!res.ok) throw new Error(`engine answered ${res.status}`);
    const reply = (await res.json()) as DraftReply;
    if ((reply.status !== 'ok' && reply.status !== 'flagged') || !reply.draft) {
      console.error('No draft for incident %s: %s %s', incidentId, reply.status, reply.error ?? '');
      return;
    }
    // A draft built from mock data marks the whole incident as mock, even if the blast radius was live.
    await pool.query(
      `UPDATE incidents SET root_cause_draft = $1, drafted_at = now(),
              telemetry_source = CASE WHEN $3 THEN 'mock' ELSE telemetry_source END
        WHERE id = $2`,
      [JSON.stringify({ status: reply.status, draft: reply.draft, validation: reply.validation }), incidentId, reply.telemetry_source === 'mock'],
    );
  } catch (err) {
    console.error('Draft failed for incident %s: %s', incidentId, (err as Error).message);
  }
}

interface Incident {
  id: string;
  alertname: string;
  service: string;
}

interface OpenIncident {
  id: string;
  status: string;
  blast_radius: string[];
  telemetry_source: Source | null;
  has_draft: boolean;
  /** No page was recorded yet, or one failed and was never delivered. */
  needs_page: boolean;
}

/**
 * POST /api/v1/alerts/webhook: Alertmanager sends alerts here.
 * Each new firing alert becomes an incident holding its blast radius; the responders are then paged and a draft is
 * requested in the background. A repeat of an alert that is still firing reuses its incident and retries whatever
 * failed last time. A resolved alert closes it. If the engine is down the incident is still stored (status
 * correlation_failed) so the alert is never lost.
 */
export function alertsRouter(
  pool: Pool,
  engineUrl: string,
  webhookSecret: string,
  paging: PagingOptions = {},
): Router {
  const router = Router();
  // Incidents whose paging or drafting is still running, so a repeat delivery cannot start it twice. One BFF replica.
  const inFlight = new Set<string>();

  /** Pages and drafts side by side: a slow model must never delay the page. */
  const followUp = async (
    incident: Incident,
    radius: string[],
    source: Source | null | undefined,
    todo: { page: boolean; draft: boolean },
  ) => {
    try {
      await Promise.all([
        todo.page &&
          pageResponders(
            pool,
            engineUrl,
            {
              id: incident.id,
              title: `${incident.alertname} on ${incident.service}`,
              alertServiceId: incident.service,
              blastRadius: radius,
              mock: source === 'mock',
            },
            paging,
          ),
        todo.draft && saveDraft(pool, engineUrl, incident, paging.engineToken),
      ]);
    } finally {
      inFlight.delete(incident.id);
    }
  };

  const openIncident = async (fingerprint: string): Promise<OpenIncident | undefined> => {
    const { rows } = await pool.query<OpenIncident>(
      `SELECT i.id, i.status, i.blast_radius, i.telemetry_source, i.root_cause_draft IS NOT NULL AS has_draft,
              NOT EXISTS (SELECT 1 FROM incident_pages p WHERE p.incident_id = i.id)
              OR EXISTS (SELECT 1 FROM incident_pages f WHERE f.incident_id = i.id AND f.status = 'failed'
                          AND NOT EXISTS (SELECT 1 FROM incident_pages s WHERE s.incident_id = i.id
                                           AND s.user_id = f.user_id AND s.status = 'sent')) AS needs_page
         FROM incidents i
        WHERE i.fingerprint = $1 AND i.resolved_at IS NULL`,
      [fingerprint],
    );
    return rows[0];
  };

  const retry = async (existing: OpenIncident, alertname: string, service: string) => {
    if (inFlight.has(existing.id)) return;
    inFlight.add(existing.id);
    let { status, blast_radius: radius, telemetry_source: source } = existing;
    try {
      if (status === 'correlation_failed') {
        const found = await correlate(engineUrl, service, paging.engineToken);
        if (found) {
          [status, radius, source] = ['open', found.impacted_services, found.telemetry_source ?? null];
          await pool.query(
            "UPDATE incidents SET status = 'open', blast_radius = $2::jsonb, telemetry_source = $3 WHERE id = $1",
            [existing.id, JSON.stringify(radius), source],
          );
        }
      }
    } catch (err) {
      // followUp will not run, so release the incident for the next delivery.
      inFlight.delete(existing.id);
      throw err;
    }
    void followUp({ id: existing.id, alertname, service }, radius, source, {
      page: existing.needs_page,
      draft: !existing.has_draft && status === 'open',
    });
  };

  /** Returns the new incident's id, or null when this alert already has an open incident. */
  const ingest = async (alert: Alert): Promise<string | null> => {
    const service = text(alert.labels?.service, 'unknown');
    const alertname = text(alert.labels?.alertname, 'alert');
    const fingerprint = fingerprintOf(alert);

    const existing = await openIncident(fingerprint);
    if (existing) {
      await retry(existing, alertname, service);
      return null;
    }

    const found = await correlate(engineUrl, service, paging.engineToken);
    const radius = found?.impacted_services ?? [];
    // The partial unique index settles two deliveries of the same alert arriving at once.
    const { rows } = await pool.query<{ id: string }>(
      `INSERT INTO incidents (title, status, alert_service_id, blast_radius, fingerprint, telemetry_source)
       VALUES ($1, $2, (SELECT id FROM services WHERE id = $3), $4::jsonb, $5, $6)
       ON CONFLICT (fingerprint) WHERE resolved_at IS NULL DO NOTHING
       RETURNING id`,
      [
        `${alertname} on ${service}`,
        found ? 'open' : 'correlation_failed',
        service,
        JSON.stringify(radius),
        fingerprint,
        found?.telemetry_source ?? null,
      ],
    );
    if (rows.length === 0) return null;
    const { id } = rows[0];
    inFlight.add(id);
    // Responders are paged even when correlation failed; only the draft needs a blast radius.
    void followUp({ id, alertname, service }, found ? radius : [service], found?.telemetry_source, {
      page: true,
      draft: Boolean(found),
    });
    return id;
  };

  // Authenticate before reading the body; this router parses its own JSON because alert batches can exceed the default 100 kB.
  router.use(requireWebhookSecret(webhookSecret), express.json({ limit: '1mb' }));

  router.post('/webhook', wrap(async (req: Request, res: Response) => {
    const alerts: unknown = req.body?.alerts;
    if (!Array.isArray(alerts) || alerts.length > MAX_ALERTS_PER_REQUEST) {
      return res.status(400).json({
        error: 'Bad Request',
        message: `Payload must contain an 'alerts' array of at most ${MAX_ALERTS_PER_REQUEST}`,
      });
    }

    const valid = (alerts as Alert[]).filter(Boolean);
    const resolved = valid.filter((a) => a.status === 'resolved').map(fingerprintOf);
    if (resolved.length) {
      await pool.query('UPDATE incidents SET resolved_at = now() WHERE fingerprint = ANY($1) AND resolved_at IS NULL', [resolved]);
    }
    const created = await Promise.all(valid.filter((a) => a.status !== 'resolved').map(ingest));
    const ids = created.filter((id): id is string => id !== null);

    console.log('[Alert Ingestion] created %d incident(s)', ids.length);
    return res.status(202).json({ status: 'accepted', alert_count: alerts.length, incident_ids: ids });
  }));

  return router;
}
