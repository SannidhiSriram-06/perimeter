import { Pool } from 'pg';
import { DirectoryMember, DirectoryService, loadRoutingDirectory } from './directory';

const ENGINE_TIMEOUT_MS = 5000;

export interface PageIncident {
  id: string;
  title: string;
  alertServiceId: string;
  blastRadius: string[];
}

export interface RouteResponder {
  user_id: string;
  name: string;
  team_id: string;
  role: string;
  seniority: string;
  score: number;
  telegram_chat_id: string | null;
}

export interface RouteReport {
  alert_service_id: string;
  primary_team_id: string;
  blast_radius: string[];
  required_skills: string[];
  primary_responder: RouteResponder | null;
  secondary_responder: RouteResponder | null;
  fallback_level: number;
  reasoning: string;
}

/** Calls the correlation engine POST /route endpoint with the live Postgres directory. */
export async function fetchRouteReport(
  engineUrl: string,
  incident: PageIncident,
  services: DirectoryService[],
  members: DirectoryMember[],
): Promise<RouteReport> {
  const baseUrl = engineUrl.replace(/\/+$/, '');
  const res = await fetch(`${baseUrl}/route`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      alert_service_id: incident.alertServiceId,
      blast_radius: incident.blastRadius,
      incident_id: incident.id,
      services,
      members,
    }),
    signal: AbortSignal.timeout(ENGINE_TIMEOUT_MS),
  });
  if (!res.ok) {
    throw new Error(`engine /route answered ${res.status}`);
  }
  return (await res.json()) as RouteReport;
}

/**
 * Resolves on-call responders for an incident via the correlation engine.
 * Never throws: failures are logged so alert ingestion is never disrupted.
 */
export async function pageResponders(
  pool: Pool,
  engineUrl: string,
  incident: PageIncident,
): Promise<void> {
  const alertServiceId = incident.alertServiceId.trim();
  if (!alertServiceId || !engineUrl.trim()) {
    console.warn('[Paging] skipped incident %s: missing alertServiceId or engineUrl', incident.id);
    return;
  }

  let services: DirectoryService[];
  let members: DirectoryMember[];
  try {
    ({ services, members } = await loadRoutingDirectory(pool));
  } catch (err) {
    console.error('[Paging] failed to load directory for incident %s: %s', incident.id, (err as Error).message);
    return;
  }

  if (services.length === 0 || members.length === 0) {
    console.warn(
      '[Paging] skipped incident %s: empty directory (services=%d, members=%d)',
      incident.id,
      services.length,
      members.length,
    );
    return;
  }

  try {
    await fetchRouteReport(engineUrl, { ...incident, alertServiceId }, services, members);
  } catch (err) {
    console.error('[Paging] routing failed for incident %s: %s', incident.id, (err as Error).message);
  }
}
