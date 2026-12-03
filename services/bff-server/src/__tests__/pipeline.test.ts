import { after, before, beforeEach, describe, mock, test } from 'node:test';
import assert from 'node:assert/strict';
import { AddressInfo } from 'net';
import http, { Server } from 'http';
import { Pool } from 'pg';
import { createApp } from '../app';
import { DATABASE_URL, skipWithoutDb } from './testDb';

// The whole alert path against a real Postgres, with stand-ins for the engine and for Telegram.
const WEBHOOK_SECRET = 'webhook-test-secret';

const listen = (server: Server) =>
  new Promise<string>((resolve) =>
    server.listen(0, '127.0.0.1', () => resolve(`http://127.0.0.1:${(server.address() as AddressInfo).port}`))
  );

const readJson = (req: http.IncomingMessage) =>
  new Promise<any>((resolve) => {
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => resolve(JSON.parse(body)));
  });

async function until<T>(check: () => Promise<T | undefined | false>): Promise<T> {
  for (let i = 0; i < 200; i++) {
    const value = await check();
    if (value) return value;
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
  throw new Error('condition not met in time');
}

describe('alert pipeline: de-duplication, resolve, paging', { skip: skipWithoutDb }, () => {
  let pool: Pool;
  let engine: Server;
  let telegram: Server;
  let bff: Server;
  let base: string;
  let engineUp = true;
  let source = 'live';
  let draftSource = 'live';
  let telegramStatus = 200;
  const engineAuth: Array<string | undefined> = [];
  const routeBodies: any[] = [];
  const sent: Array<{ url: string; body: any }> = [];
  const run = Date.now();
  let seq = 0;

  const responder = (user_id: string, name: string, chat: string | null, team = 'team-payments') => ({
    user_id,
    name,
    team_id: team,
    role: team === 'admin' ? 'Primary Responder (Emergency Admin Escalation)' : 'Primary Responder (Lead)',
    seniority: 'lead',
    score: 90,
    telegram_chat_id: chat,
  });
  let route = { primary_responder: responder('100102', 'Sara Senior', '555001'), secondary_responder: responder('100101', 'Dev Dave', 'chat_101') };

  before(async () => {
    pool = new Pool({ connectionString: DATABASE_URL });
    engine = http.createServer(async (req, res) => {
      const body = await readJson(req);
      engineAuth.push(req.headers.authorization);
      if (!engineUp) return void res.writeHead(503).end();
      res.writeHead(200, { 'content-type': 'application/json' });
      if (req.url === '/route') {
        routeBodies.push(body);
        return void res.end(JSON.stringify(route));
      }
      if (req.url === '/draft') {
        return void res.end(JSON.stringify({ status: 'ok', draft: { incident_id: body.incident_id }, validation: {}, telemetry_source: draftSource }));
      }
      res.end(JSON.stringify({ impacted_services: [body.service, 'payment-gateway'], telemetry_source: source }));
    });
    telegram = http.createServer(async (req, res) => {
      sent.push({ url: req.url ?? '', body: await readJson(req) });
      res.writeHead(telegramStatus, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ ok: telegramStatus === 200 }));
    });
    const engineUrl = await listen(engine);
    const telegramUrl = await listen(telegram);
    bff = createApp({
      pool,
      authSecret: 'pipeline-test-secret',
      correlationUrl: engineUrl,
      webhookSecret: WEBHOOK_SECRET,
      engineToken: 'engine-test-token',
      paging: { botToken: 'bot-token', apiUrl: telegramUrl, defaultChatId: '999000', dashboardUrl: 'http://dash.test', retryDelayMs: 1 },
    }).listen(0);
    await new Promise((resolve) => bff.once('listening', resolve));
    base = `http://127.0.0.1:${(bff.address() as AddressInfo).port}`;
  });

  beforeEach(() => {
    engineUp = true;
    source = draftSource = 'live';
    telegramStatus = 200;
    sent.length = 0;
    routeBodies.length = 0;
    route = { primary_responder: responder('100102', 'Sara Senior', '555001'), secondary_responder: responder('100101', 'Dev Dave', 'chat_101') };
  });

  after(async () => {
    await new Promise((resolve) => setTimeout(resolve, 300));
    await pool.query('DELETE FROM incidents WHERE title LIKE $1', [`Pipe${run}%`]);
    bff.close();
    engine.close();
    telegram.close();
    await pool.end();
  });

  const alert = (name = `Pipe${run}x${++seq}`, extra: object = {}) => ({
    status: 'firing',
    labels: { alertname: name, service: 'checkout-service' },
    ...extra,
  });

  const post = async (...alerts: object[]) => {
    const res = await fetch(`${base}/api/v1/alerts/webhook`, {
      method: 'POST',
      headers: { 'content-type': 'application/json', authorization: `Bearer ${WEBHOOK_SECRET}` },
      body: JSON.stringify({ alerts }),
    });
    assert.equal(res.status, 202);
    return ((await res.json()) as { incident_ids: string[] }).incident_ids;
  };

  const pages = async (id: string) =>
    (await pool.query('SELECT user_id, status FROM incident_pages WHERE incident_id = $1 ORDER BY id', [id])).rows;
  const pagesWhen = (id: string, count: number) => until(async () => {
    const rows = await pages(id);
    return rows.length >= count && rows;
  });
  const incident = async (id: string) => (await pool.query('SELECT * FROM incidents WHERE id = $1', [id])).rows[0];

  test('pages the routed responders on Telegram and records each outcome', async () => {
    const [id] = await post(alert());
    assert.deepEqual(await pagesWhen(id, 2), [
      { user_id: '100102', status: 'sent' },
      { user_id: '100101', status: 'skipped' }, // seed placeholder chat id: nothing to send to
    ]);
    assert.equal(sent.length, 1);
    assert.equal(sent[0].url, '/botbot-token/sendMessage');
    assert.equal(sent[0].body.chat_id, '555001');
    assert.match(sent[0].body.text, /checkout-service/);
    assert.match(sent[0].body.text, /http:\/\/dash\.test/);
    assert.deepEqual(routeBodies[0].blast_radius, ['checkout-service', 'payment-gateway']);
    assert.ok(engineAuth.every((header) => header === 'Bearer engine-test-token'));
  });

  test('sends an admin escalation to the default chat', async () => {
    route = { primary_responder: responder('10001', 'Alex Admin', 'chat_admin', 'admin'), secondary_responder: null as any };
    const [id] = await post(alert());
    assert.deepEqual(await pagesWhen(id, 1), [{ user_id: '10001', status: 'sent' }]);
    assert.equal(sent[0].body.chat_id, '999000');
  });

  test('retries a failing Telegram call and records the failure', async () => {
    telegramStatus = 500;
    const logged = mock.method(console, 'error', () => undefined);
    try {
      const [id] = await post(alert());
      assert.equal((await pagesWhen(id, 2))[0].status, 'failed');
      assert.equal(sent.length, 3);
    } finally {
      logged.mock.restore();
    }
  });

  test('a repeat of a firing alert reuses the incident and does not page again', async () => {
    const repeated = alert();
    const [id] = await post(repeated);
    await pagesWhen(id, 2);
    assert.deepEqual(await post(repeated), []);
    assert.deepEqual(await post(repeated, repeated), []);
    await new Promise((resolve) => setTimeout(resolve, 150));
    assert.equal((await pages(id)).length, 2);
    assert.equal(sent.length, 1);
  });

  test('a repeat retries a page that failed', async () => {
    telegramStatus = 500;
    const logged = mock.method(console, 'error', () => undefined);
    const repeated = alert();
    let id: string;
    try {
      [id] = await post(repeated);
      await pagesWhen(id, 2);
    } finally {
      logged.mock.restore();
    }
    telegramStatus = 200;
    await new Promise((resolve) => setTimeout(resolve, 100));
    await post(repeated);
    await until(async () => (await pages(id)).some((p) => p.user_id === '100102' && p.status === 'sent'));
  });

  test('a repeat retries a correlation that failed', async () => {
    engineUp = false;
    const logged = mock.method(console, 'error', () => undefined);
    const repeated = alert();
    let id: string;
    try {
      [id] = await post(repeated);
      assert.equal((await incident(id)).status, 'correlation_failed');
      await new Promise((resolve) => setTimeout(resolve, 100));
    } finally {
      logged.mock.restore();
    }
    engineUp = true;
    await post(repeated);
    const row = await until(async () => {
      const current = await incident(id);
      return current.root_cause_draft && current;
    });
    assert.equal(row.status, 'open');
    assert.deepEqual(row.blast_radius, ['checkout-service', 'payment-gateway']);
    assert.ok(row.drafted_at);
  });

  test('a resolved alert closes the incident, and the next firing opens a new one', async () => {
    const name = `Pipe${run}resolve`;
    const [first] = await post(alert(name, { fingerprint: `${run}-r` }));
    assert.deepEqual(await post(alert(name, { fingerprint: `${run}-r`, status: 'resolved' })), []);
    assert.ok((await incident(first)).resolved_at);
    const [second] = await post(alert(name, { fingerprint: `${run}-r` }));
    assert.ok(second && second !== first);
  });

  test('records when the blast radius or the draft came from mock data', async () => {
    const [live] = await post(alert());
    source = 'mock';
    const [mocked] = await post(alert());
    source = 'live';
    draftSource = 'mock';
    const [mockDraft] = await post(alert());
    await until(async () => (await incident(mockDraft)).telemetry_source === 'mock');
    assert.equal((await incident(live)).telemetry_source, 'live');
    assert.equal((await incident(mocked)).telemetry_source, 'mock');
    assert.match(sent.find((m) => m.body.text.includes('MOCK'))!.body.text, /MOCK DATA/);
  });

  test('the incidents API returns pages, resolve time and telemetry source', async () => {
    const [id] = await post(alert());
    await pagesWhen(id, 2);
    const login = await fetch(`${base}/api/v1/auth/login`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ id: '10001', password: 'perimeter-dev' }),
    });
    const { token } = (await login.json()) as { token: string };
    const res = await fetch(`${base}/api/v1/incidents`, { headers: { authorization: `Bearer ${token}` } });
    const found = ((await res.json()) as { incidents: any[] }).incidents.find((i) => i.id === id);
    assert.equal(found.telemetry_source, 'live');
    assert.equal(found.resolved_at, null);
    assert.deepEqual(found.pages.map((p: any) => [p.name, p.status]), [['Sara Senior', 'sent'], ['Dev Dave', 'skipped']]);
  });

  test('an admin can set a real Telegram chat id, and bad ones are refused', async () => {
    const login = await fetch(`${base}/api/v1/auth/login`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ id: '10001', password: 'perimeter-dev' }),
    });
    const { token } = (await login.json()) as { token: string };
    const patch = (chat: unknown) =>
      fetch(`${base}/api/v1/members/100101/status`, {
        method: 'PATCH',
        headers: { 'content-type': 'application/json', authorization: `Bearer ${token}` },
        body: JSON.stringify({ telegram_chat_id: chat }),
      });
    const before = (await pool.query("SELECT telegram_chat_id FROM team_members WHERE user_id = '100101'")).rows[0].telegram_chat_id;
    try {
      assert.equal((await patch('not-a-number')).status, 400);
      const ok = await patch('-100200300');
      assert.equal(((await ok.json()) as any).member.telegram_chat_id, '-100200300');
      const cleared = await patch('');
      assert.equal(((await cleared.json()) as any).member.telegram_chat_id, null);
    } finally {
      await pool.query("UPDATE team_members SET telegram_chat_id = $1 WHERE user_id = '100101'", [before]);
    }
  });
});

describe('seeded service skills', { skip: skipWithoutDb }, () => {
  test('the routing directory gives every seeded service its required skills', async () => {
    const pool = new Pool({ connectionString: DATABASE_URL });
    try {
      const { loadRoutingDirectory } = await import('../paging/directory');
      const { services } = await loadRoutingDirectory(pool);
      const gateway = services.find((s) => s.id === 'payment-gateway')!;
      assert.deepEqual(gateway.skills, ['go', 'distributed-systems', 'payments']);
      assert.ok(services.every((s) => s.skills.length > 0));
    } finally {
      await pool.end();
    }
  });
});
