import { describe, mock, test } from 'node:test';
import assert from 'node:assert/strict';
import http, { Server } from 'node:http';
import { AddressInfo } from 'node:net';
import { Pool } from 'pg';
import { loadRoutingDirectory } from '../paging/directory';
import { pageResponders } from '../paging/page';
import { createTelegramSender } from '../paging/telegram';

const listen = (server: Server) =>
  new Promise<string>((resolve) =>
    server.listen(0, '127.0.0.1', () => resolve(`http://127.0.0.1:${(server.address() as AddressInfo).port}`)),
  );

describe('loadRoutingDirectory', () => {
  test('reads services and team members joined with users from Postgres', async () => {
    const queries: string[] = [];
    const fakePool = {
      query: async (sql: string) => {
        queries.push(sql);
        if (sql.includes('FROM services')) {
          return {
            rows: [
              { id: 'checkout-service', name: 'Checkout Service', owning_team_id: 'team-payments', tier: null },
              { id: 'orphan-service', name: 'Orphan', owning_team_id: null, tier: 'low' },
            ],
          };
        }
        if (sql.includes('FROM team_members')) {
          return {
            rows: [
              {
                user_id: '200101',
                team_id: 'team-payments',
                name: 'Real Engineer',
                seniority: null,
                skills: null,
                telegram_chat_id: 'tg_200101',
                is_on_leave: null,
                on_call_status: true,
              },
            ],
          };
        }
        throw new Error(`Unexpected SQL: ${sql}`);
      },
    } as unknown as Pool;

    const dir = await loadRoutingDirectory(fakePool);
    assert.equal(queries.length, 2);
    assert.deepEqual(dir.services, [
      { id: 'checkout-service', name: 'Checkout Service', owning_team_id: 'team-payments', tier: 'medium' },
    ]);
    assert.deepEqual(dir.members, [
      {
        user_id: '200101',
        team_id: 'team-payments',
        name: 'Real Engineer',
        seniority: 'mid',
        skills: [],
        telegram_chat_id: 'tg_200101',
        is_on_leave: false,
        on_call_status: true,
      },
    ]);
  });
});

describe('pageResponders', () => {
  test('calls engine POST /route with real Postgres directory so seeded fixtures are never used', async () => {
    const received: Array<{ method?: string; url?: string; body: Record<string, unknown> }> = [];
    const engine = http.createServer((req, res) => {
      let raw = '';
      req.on('data', (c) => (raw += c));
      req.on('end', () => {
        received.push({ method: req.method, url: req.url, body: JSON.parse(raw) as Record<string, unknown> });
        res.writeHead(200, { 'content-type': 'application/json' });
        res.end(
          JSON.stringify({
            alert_service_id: 'billing-api',
            primary_team_id: 'team-billing',
            blast_radius: ['billing-api', 'ledger-db'],
            required_skills: [],
            primary_responder: {
              user_id: '900001',
              name: 'Alice Billing',
              team_id: 'team-billing',
              role: 'Primary Responder (Lead)',
              seniority: 'lead',
              score: 85.0,
              telegram_chat_id: 'tg_alice',
            },
            secondary_responder: {
              user_id: '900002',
              name: 'Bob Billing',
              team_id: 'team-billing',
              role: 'Secondary Responder (Mid / On-Call)',
              seniority: 'mid',
              score: 70.0,
              telegram_chat_id: 'tg_bob',
            },
            fallback_level: 0,
            candidate_scores: [],
            reasoning: 'Level 0 match',
          }),
        );
      });
    });
    const engineUrl = await listen(engine);

    const fakePool = {
      query: async (sql: string) => {
        if (sql.includes('FROM services')) {
          return {
            rows: [
              { id: 'billing-api', name: 'Billing API', owning_team_id: 'team-billing', tier: 'critical' },
              { id: 'ledger-db', name: 'Ledger DB', owning_team_id: 'team-billing', tier: 'high' },
            ],
          };
        }
        return {
          rows: [
            {
              user_id: '900001',
              team_id: 'team-billing',
              name: 'Alice Billing',
              seniority: 'lead',
              skills: ['go', 'postgres'],
              telegram_chat_id: 'tg_alice',
              is_on_leave: false,
              on_call_status: true,
            },
            {
              user_id: '900002',
              team_id: 'team-billing',
              name: 'Bob Billing',
              seniority: 'mid',
              skills: ['postgres'],
              telegram_chat_id: 'tg_bob',
              is_on_leave: false,
              on_call_status: true,
            },
          ],
        };
      },
    } as unknown as Pool;

    try {
      await pageResponders(fakePool, `${engineUrl}/`, {
        id: '00000000-0000-0000-0000-000000000002',
        title: 'BillingErrors on billing-api',
        alertServiceId: 'billing-api',
        blastRadius: ['billing-api', 'ledger-db'],
      });

      assert.equal(received.length, 1);
      assert.equal(received[0].method, 'POST');
      assert.equal(received[0].url, '/route');
      assert.deepEqual(received[0].body, {
        alert_service_id: 'billing-api',
        blast_radius: ['billing-api', 'ledger-db'],
        incident_id: '00000000-0000-0000-0000-000000000002',
        services: [
          { id: 'billing-api', name: 'Billing API', owning_team_id: 'team-billing', tier: 'critical' },
          { id: 'ledger-db', name: 'Ledger DB', owning_team_id: 'team-billing', tier: 'high' },
        ],
        members: [
          {
            user_id: '900001',
            team_id: 'team-billing',
            name: 'Alice Billing',
            seniority: 'lead',
            skills: ['go', 'postgres'],
            telegram_chat_id: 'tg_alice',
            is_on_leave: false,
            on_call_status: true,
          },
          {
            user_id: '900002',
            team_id: 'team-billing',
            name: 'Bob Billing',
            seniority: 'mid',
            skills: ['postgres'],
            telegram_chat_id: 'tg_bob',
            is_on_leave: false,
            on_call_status: true,
          },
        ],
      });
    } finally {
      engine.close();
    }
  });

  const populatedPool = (services: Array<Record<string, unknown>>, members: Array<Record<string, unknown>>) =>
    ({
      query: async (sql: string) => ({
        rows: sql.includes('FROM services') ? services : members,
      }),
    }) as unknown as Pool;

  const sampleServices = [
    { id: 'checkout-service', name: 'Checkout Service', owning_team_id: 'team-payments', tier: 'high' },
  ];
  const sampleMembers = [
    {
      user_id: '200101',
      team_id: 'team-payments',
      name: 'Alice',
      seniority: 'senior',
      skills: ['payments'],
      telegram_chat_id: 'tg_alice',
      is_on_leave: false,
      on_call_status: true,
    },
  ];

  test('skips /route and does not throw when directory has no services or no members', async () => {
    let routeCalls = 0;
    const engine = http.createServer((_req, res) => {
      routeCalls++;
      res.writeHead(200).end('{}');
    });
    const engineUrl = await listen(engine);
    const warned = mock.method(console, 'warn', () => undefined);

    try {
      await assert.doesNotReject(() =>
        pageResponders(populatedPool([], sampleMembers), engineUrl, {
          id: '00000000-0000-0000-0000-000000000003',
          title: 'Alert',
          alertServiceId: 'checkout-service',
          blastRadius: [],
        }),
      );
      await assert.doesNotReject(() =>
        pageResponders(populatedPool(sampleServices, []), engineUrl, {
          id: '00000000-0000-0000-0000-000000000004',
          title: 'Alert',
          alertServiceId: 'checkout-service',
          blastRadius: [],
        }),
      );
      assert.equal(routeCalls, 0);
    } finally {
      warned.mock.restore();
      engine.close();
    }
  });

  test('never throws when correlation engine returns 503 or invalid JSON or is unreachable', async () => {
    let mode: '503' | 'bad_json' = '503';
    const engine = http.createServer((_req, res) => {
      if (mode === '503') {
        res.writeHead(503).end('unavailable');
        return;
      }
      res.writeHead(200, { 'content-type': 'application/json' }).end('not-json');
    });
    const engineUrl = await listen(engine);
    const logged = mock.method(console, 'error', () => undefined);
    const pool = populatedPool(sampleServices, sampleMembers);
    const incident = {
      id: '00000000-0000-0000-0000-000000000005',
      title: 'Alert',
      alertServiceId: 'checkout-service',
      blastRadius: ['checkout-service'],
    };

    try {
      await assert.doesNotReject(() => pageResponders(pool, engineUrl, incident));

      mode = 'bad_json';
      await assert.doesNotReject(() => pageResponders(pool, engineUrl, incident));

      await new Promise<void>((resolve) => engine.close(() => resolve()));
      await assert.doesNotReject(() => pageResponders(pool, engineUrl, incident));
    } finally {
      logged.mock.restore();
      if (engine.listening) engine.close();
    }
  });

  test('handles unknown or empty alertServiceId without throwing', async () => {
    const receivedServices: string[] = [];
    const engine = http.createServer((req, res) => {
      let raw = '';
      req.on('data', (c) => (raw += c));
      req.on('end', () => {
        const parsed = JSON.parse(raw) as { alert_service_id: string };
        receivedServices.push(parsed.alert_service_id);
        res.writeHead(200, { 'content-type': 'application/json' }).end(
          JSON.stringify({
            alert_service_id: parsed.alert_service_id,
            primary_team_id: 'unknown',
            blast_radius: [],
            required_skills: [],
            primary_responder: null,
            secondary_responder: null,
            fallback_level: 3,
            reasoning: 'Unknown service',
          }),
        );
      });
    });
    const engineUrl = await listen(engine);
    const pool = populatedPool(sampleServices, sampleMembers);
    const warned = mock.method(console, 'warn', () => undefined);

    try {
      await assert.doesNotReject(() =>
        pageResponders(pool, engineUrl, {
          id: '00000000-0000-0000-0000-000000000006',
          title: 'Alert on empty service',
          alertServiceId: '   ',
          blastRadius: [],
        }),
      );
      await assert.doesNotReject(() =>
        pageResponders(pool, engineUrl, {
          id: '00000000-0000-0000-0000-000000000007',
          title: 'Alert on unknown service',
          alertServiceId: 'unknown-service',
          blastRadius: ['unknown-service'],
        }),
      );
      assert.deepEqual(receivedServices, ['unknown-service']);
    } finally {
      warned.mock.restore();
      engine.close();
    }
  });

  test('never throws when Postgres directory query fails', async () => {
    const failingPool = {
      query: async () => {
        throw new Error('connection refused');
      },
    } as unknown as Pool;
    const logged = mock.method(console, 'error', () => undefined);

    try {
      await assert.doesNotReject(() =>
        pageResponders(failingPool, 'http://127.0.0.1:8000', {
          id: '00000000-0000-0000-0000-000000000008',
          title: 'Alert',
          alertServiceId: 'checkout-service',
          blastRadius: [],
        }),
      );
    } finally {
      logged.mock.restore();
    }
  });
});

describe('createTelegramSender', () => {
  test('returns skipped when TELEGRAM_BOT_TOKEN is empty', async () => {
    const send = createTelegramSender('');
    assert.equal(await send('chat_101', 'hello'), 'skipped');
  });

  test('sends message via Telegram Bot API and never logs token on failure', async () => {
    const secretToken = '999999:SECRET_TEST_TOKEN';
    let mode: 'ok' | 'fail' = 'ok';
    const received: Array<{ url?: string; body: Record<string, unknown> }> = [];
    const tgServer = http.createServer((req, res) => {
      let raw = '';
      req.on('data', (c) => (raw += c));
      req.on('end', () => {
        received.push({ url: req.url, body: JSON.parse(raw) as Record<string, unknown> });
        res.writeHead(mode === 'ok' ? 200 : 500).end('{}');
      });
    });
    const baseUrl = await listen(tgServer);
    const errors: string[] = [];
    const logged = mock.method(console, 'error', (...args: unknown[]) => {
      errors.push(args.map(String).join(' '));
    });

    try {
      const send = createTelegramSender(secretToken, baseUrl);
      assert.equal(await send('chat_101', 'Incident alert'), 'sent');
      assert.equal(received.length, 1);
      assert.equal(received[0].url, `/bot${secretToken}/sendMessage`);
      assert.deepEqual(received[0].body, { chat_id: 'chat_101', text: 'Incident alert' });

      mode = 'fail';
      assert.equal(await send('chat_101', 'Incident alert'), 'failed');
      assert.equal(errors.some((e) => e.includes(secretToken)), false);
    } finally {
      logged.mock.restore();
      tgServer.close();
    }
  });
});
