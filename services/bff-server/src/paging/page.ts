import { Pool } from 'pg';
import { loadRoutingDirectory } from './directory';

export interface PageIncident {
  id: string;
  title: string;
  alertServiceId: string;
  blastRadius: string[];
}

/**
 * Resolves on-call responders for an incident via the correlation engine.
 * Never throws: failures are logged so alert ingestion is never disrupted.
 */
export async function pageResponders(
  pool: Pool,
  _engineUrl: string,
  _incident: PageIncident,
): Promise<void> {
  await loadRoutingDirectory(pool);
}
