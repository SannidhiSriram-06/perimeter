import { Pool } from 'pg';
import { engineHeaders } from '../engine';
import { DirectoryMember, DirectoryService, loadRoutingDirectory, RoutingDirectory } from './directory';
import { isChatId, sendTelegram } from './telegram';

const ENGINE_TIMEOUT_MS = 5000;

export interface PageIncident {
  id: string;
  title: string;
  alertServiceId: string;
  blastRadius: string[];
  /** True when the blast radius was built from mock sample data. */
  mock?: boolean;
}

export interface PagingOptions {
  engineToken?: string;
  /** Without a bot token every page is recorded as "skipped". */
  botToken?: string;
  /** Telegram chat for admin escalations: the admin is not in the team directory. */
  defaultChatId?: string;
  dashboardUrl?: string;
  apiUrl?: string;
  retryDelayMs?: number;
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
  engineToken?: string,
  admin?: { userId?: string; name?: string; telegramChatId?: string },
): Promise<RouteReport> {
  const baseUrl = engineUrl.replace(/\/+$/, '');
  const payload: Record<string, unknown> = {
    alert_service_id: incident.alertServiceId,
    blast_radius: incident.blastRadius,
    incident_id: incident.id,
    services,
    members,
  };
  if (admin?.userId) payload.admin_user_id = admin.userId;
  if (admin?.name) payload.admin_name = admin.name;
  if (admin?.telegramChatId) payload.admin_telegram_chat_id = admin.telegramChatId;

  const res = await fetch(`${baseUrl}/route`, {
    method: 'POST',
    headers: engineHeaders(engineToken),
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(ENGINE_TIMEOUT_MS),
  });
  if (!res.ok) {
    throw new Error(`engine /route answered ${res.status}`);
  }
  return (await res.json()) as RouteReport;
}

function message(incident: PageIncident, responder: RouteResponder, { dashboardUrl }: PagingOptions): string {
  const lines = [
    ...(incident.mock ? ['MOCK DATA: built from sample telemetry, not from your cluster.'] : []),
    `Perimeter page: ${incident.title}`,
    `Your role: ${responder.role}`,
    `Alerting service: ${incident.alertServiceId}`,
    `Blast radius: ${incident.blastRadius.join(', ') || 'unknown'}`,
  ];
  if (dashboardUrl) {
    const path = responder.team_id === 'admin' ? `/admin/incidents/${incident.id}` : '/team';
    lines.push(`${dashboardUrl.replace(/\/+$/, '')}${path}`);
  }
  // Telegram rejects messages over 4096 characters.
  return lines.join('\n').slice(0, 4000);
}

/** Messages one responder and records the outcome in incident_pages. */
async function notify(pool: Pool, incident: PageIncident, responder: RouteResponder, options: PagingOptions) {
  const chatId =
    responder.team_id === 'admin' && !isChatId(responder.telegram_chat_id)
      ? options.defaultChatId
      : responder.telegram_chat_id;
  let status: 'sent' | 'failed' | 'skipped' = 'skipped';
  if (options.botToken && isChatId(chatId)) {
    const target = { botToken: options.botToken, apiUrl: options.apiUrl, retryDelayMs: options.retryDelayMs };
    status = (await sendTelegram(target, chatId, message(incident, responder, options))) ? 'sent' : 'failed';
  }
  await pool.query('INSERT INTO incident_pages (incident_id, user_id, role, status) VALUES ($1, $2, $3, $4)', [
    incident.id,
    responder.user_id,
    responder.role,
    status,
  ]);
}

/**
 * Picks the on-call responders for an incident through the correlation engine, messages them on Telegram and records
 * each outcome. People already messaged for this incident are left alone.
 * Never throws: failures are logged so alert ingestion is never disrupted.
 */
export async function pageResponders(
  pool: Pool,
  engineUrl: string,
  incident: PageIncident,
  options: PagingOptions = {},
): Promise<void> {
  const alertServiceId = incident.alertServiceId.trim();
  if (!alertServiceId || !engineUrl.trim()) {
    console.warn('[Paging] skipped incident %s: missing alertServiceId or engineUrl', incident.id);
    return;
  }

  let services: DirectoryService[];
  let members: DirectoryMember[];
  let admin: RoutingDirectory['admin'];
  try {
    ({ services, members, admin } = await loadRoutingDirectory(pool));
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
    const target = { ...incident, alertServiceId };
    const report = await fetchRouteReport(engineUrl, target, services, members, options.engineToken, {
      ...admin,
      telegramChatId: options.defaultChatId,
    });
    const { rows } = await pool.query<{ user_id: string }>(
      "SELECT user_id FROM incident_pages WHERE incident_id = $1 AND status = 'sent'",
      [incident.id],
    );
    const paged = new Set(rows.map((r) => r.user_id));
    for (const responder of [report.primary_responder, report.secondary_responder]) {
      if (!responder || paged.has(responder.user_id)) continue;
      paged.add(responder.user_id);
      await notify(pool, target, responder, options);
    }
  } catch (err) {
    console.error('[Paging] routing failed for incident %s: %s', incident.id, (err as Error).message);
  }
}
