import { parseIncidentDetails, type Incident } from '../api/incidents';
import type { Tone } from './ui';

export const isFinal = (incident: Incident): boolean => incident.status === 'final' || Boolean(incident.finalized_at);

const LABELS = {
  ok: { tone: 'ok', label: 'Ready' },
  flagged: { tone: 'warn', label: 'Flagged for review' },
  none: { tone: 'pending', label: 'No draft' },
} as const;

/** What the validator made of the draft, regardless of whether it has been signed off. */
export function draftState(incident: Incident): { tone: Tone; label: string } {
  return LABELS[parseIncidentDetails(incident).status];
}

/** Where an incident's report stands, for status marks and filters. */
export function reportState(incident: Incident): { tone: Tone; label: string } {
  if (isFinal(incident)) return { tone: 'ink', label: 'Finalized' };
  return LABELS[parseIncidentDetails(incident).status];
}
