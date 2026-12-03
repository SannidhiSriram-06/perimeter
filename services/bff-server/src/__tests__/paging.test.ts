import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import http, { Server } from 'node:http';
import { AddressInfo } from 'node:net';
import { Pool } from 'pg';
import { loadRoutingDirectory } from '../paging/directory';
import { pageResponders } from '../paging/page';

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
});
