// Small presentational pieces shared by the pages.
import { type ReactNode, useEffect, useState } from 'react';
import { fetchTeams, type Team } from '../api/directory';

export type Tone = 'ok' | 'warn' | 'hot' | 'ink' | 'pending';

/** Status as a square mark plus words, so colour is never the only signal. */
export function Status({ tone, children, ...rest }: Readonly<{ tone: Tone; children: ReactNode; 'data-testid'?: string }>) {
  return (
    <span className={`status status-${tone}`} {...rest}>
      {children}
    </span>
  );
}

export function PageHead({ kicker, title, lead, children }: Readonly<{ kicker?: string; title: string; lead?: string; children?: ReactNode }>) {
  return (
    <header className="page-head">
      <div>
        {kicker && <p className="lab">{kicker}</p>}
        <h1 className="display page-title">{title}</h1>
        {lead && <p className="lead">{lead}</p>}
      </div>
      {children}
    </header>
  );
}

/** A row of big numbers in ruled cells; a flagged cell is painted yellow. */
export function StatStrip({ cells }: Readonly<{ cells: Array<{ label: string; value: ReactNode; flag?: boolean }> }>) {
  return (
    <dl className="stats" style={{ gridTemplateColumns: `repeat(${cells.length}, minmax(0, 1fr))` }}>
      {cells.map((cell) => (
        <div key={cell.label} className={cell.flag ? 'flag' : undefined}>
          <dt className="lab">{cell.label}</dt>
          <dd className="display">{cell.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** "4 min ago", "3 h ago", "2 d ago". */
export function ago(iso: string, now = Date.now()): string {
  const seconds = Math.max(0, (now - new Date(iso).getTime()) / 1000);
  if (Number.isNaN(seconds)) return '—';
  if (seconds < 60) return 'just now';
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

export function Avatar({ name }: Readonly<{ name: string }>) {
  const initials = name.split(/\s+/).slice(0, 2).map((part) => part.charAt(0).toUpperCase()).join('');
  return <span className="avatar" aria-hidden="true">{initials}</span>;
}

/** A titled bullet list from a postmortem draft; renders nothing when there are no items. */
export function PostmortemList({ title, items }: Readonly<{ title: string; items?: string[] }>) {
  if (!items || items.length === 0) return null;
  return (
    <div>
      <h3 className="eyebrow">{title}</h3>
      <ul>{items.map((item) => <li key={item}>{item}</li>)}</ul>
    </div>
  );
}

/** Teams visible to the signed-in user. Names are a nicety, so a failure just leaves the list empty. */
export function useTeams(): Team[] {
  const [teams, setTeams] = useState<Team[]>([]);
  useEffect(() => {
    let active = true;
    fetchTeams()
      .then((res) => {
        if (active) setTeams(res.teams ?? []);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);
  return teams;
}

export const teamName = (teams: readonly Team[], id: string | null): string =>
  teams.find((team) => team.id === id)?.name ?? id ?? 'Unassigned';

export function MockDataWarning({ source }: Readonly<{ source?: string | null }>) {
  if (source !== 'mock') return null;
  return (
    <div role="alert" className="banner">
      <strong>Built from mock sample data.</strong> This incident does not describe your cluster. Do not act on it.
    </div>
  );
}

export function UncheckedNote() {
  return <p className="muted">The root cause and next steps are the model's suggestion. They are not fact-checked.</p>;
}
