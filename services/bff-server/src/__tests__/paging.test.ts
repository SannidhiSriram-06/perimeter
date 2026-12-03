import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import { Pool } from 'pg';
import { loadRoutingDirectory } from '../paging/directory';
import { pageResponders } from '../paging/page';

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
  test('reads directory from Postgres and resolves without throwing', async () => {
    let queried = 0;
    const fakePool = {
      query: async () => {
        queried++;
        return { rows: [] };
      },
    } as unknown as Pool;

    await assert.doesNotReject(() =>
      pageResponders(fakePool, 'http://127.0.0.1:8000', {
        id: '00000000-0000-0000-0000-000000000001',
        title: 'HighLatency on checkout-service',
        alertServiceId: 'checkout-service',
        blastRadius: ['checkout-service', 'payment-gateway'],
      }),
    );
    assert.equal(queried, 2);
  });
});
