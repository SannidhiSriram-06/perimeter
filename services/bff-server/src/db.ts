import { readFileSync } from 'node:fs';
import { Pool, PoolConfig } from 'pg';

/**
 * Creates the Postgres connection pool from DATABASE_URL.
 * When DATABASE_CA_FILE is set, enables verified TLS using that CA bundle (for RDS).
 * Throws at startup if DATABASE_URL is missing or the CA file cannot be read.
 */
export function createPool(
  connectionString: string | undefined = process.env.DATABASE_URL,
  caFile: string | undefined = process.env.DATABASE_CA_FILE,
): Pool {
  if (!connectionString) {
    throw new Error('DATABASE_URL is not set');
  }
  const config: PoolConfig = {
    connectionString,
    max: 10,
    idleTimeoutMillis: 30_000,
    // Fail fast instead of queueing forever when the database is slow or unreachable.
    connectionTimeoutMillis: 5_000,
    statement_timeout: 10_000,
  };
  if (caFile) {
    config.ssl = {
      ca: readFileSync(caFile, 'utf8'),
      rejectUnauthorized: true,
    };
  }
  return new Pool(config);
}
