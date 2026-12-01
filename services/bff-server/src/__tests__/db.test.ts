import { afterEach, describe, test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createPool } from '../db';

describe('createPool', () => {
  const originalCaFile = process.env.DATABASE_CA_FILE;
  const tempDirs: string[] = [];

  afterEach(() => {
    if (originalCaFile === undefined) {
      delete process.env.DATABASE_CA_FILE;
    } else {
      process.env.DATABASE_CA_FILE = originalCaFile;
    }
    while (tempDirs.length > 0) {
      const dir = tempDirs.pop();
      if (dir) rmSync(dir, { recursive: true, force: true });
    }
  });

  test('throws when DATABASE_URL is missing', () => {
    assert.throws(() => createPool(''), /DATABASE_URL is not set/);
  });

  test('omits ssl config when DATABASE_CA_FILE is unset', async () => {
    delete process.env.DATABASE_CA_FILE;
    const pool = createPool('postgres://perimeter:pass@127.0.0.1:5432/perimeter_db');
    try {
      assert.equal(pool.options.ssl, undefined);
    } finally {
      await pool.end();
    }
  });

  test('configures verified TLS with ca when DATABASE_CA_FILE is set', async () => {
    const dir = mkdtempSync(join(tmpdir(), 'perimeter-db-test-'));
    tempDirs.push(dir);
    const caPath = join(dir, 'rds-ca.pem');
    const fakePem = '-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n';
    writeFileSync(caPath, fakePem, 'utf8');

    process.env.DATABASE_CA_FILE = caPath;
    const pool = createPool('postgres://perimeter:pass@rds.internal:5432/perimeter_db');
    try {
      assert.deepEqual(pool.options.ssl, {
        ca: fakePem,
        rejectUnauthorized: true,
      });
    } finally {
      await pool.end();
    }
  });

  test('fails fast when DATABASE_CA_FILE does not exist', () => {
    process.env.DATABASE_CA_FILE = join(tmpdir(), 'missing-ca-bundle-does-not-exist.pem');
    assert.throws(() => createPool('postgres://perimeter:pass@rds.internal:5432/perimeter_db'));
  });
});
