import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import { Pool } from 'pg';
import { pageResponders } from '../paging/page';

describe('pageResponders', () => {
  test('resolves without throwing when called with valid contract arguments', async () => {
    const fakePool = { query: async () => ({ rows: [] }) } as unknown as Pool;
    await assert.doesNotReject(() =>
      pageResponders(fakePool, 'http://127.0.0.1:8000', {
        id: '00000000-0000-0000-0000-000000000001',
        title: 'HighLatency on checkout-service',
        alertServiceId: 'checkout-service',
        blastRadius: ['checkout-service', 'payment-gateway'],
      }),
    );
  });
});
