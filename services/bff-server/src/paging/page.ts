import { Pool } from 'pg';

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
  _pool: Pool,
  _engineUrl: string,
  _incident: PageIncident,
): Promise<void> {
  // Implementation added in subsequent stages.
}
