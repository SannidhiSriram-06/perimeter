import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { fetchIncidents, type Incident } from '../../api/incidents';
import EmptyState from '../../components/EmptyState';
import { draftState, isFinal, reportState } from '../../components/reportState';
import { PageHead, StatStrip, Status, ago, teamName, useTeams } from '../../components/ui';

const FILTERS = {
  All: () => true,
  Open: (incident: Incident) => !isFinal(incident),
  Flagged: (incident: Incident) => reportState(incident).tone === 'warn',
  Final: isFinal,
};
type Filter = keyof typeof FILTERS;

function Filters({ value, onChange }: Readonly<{ value: Filter; onChange: (f: Filter) => void }>) {
  return (
    <fieldset className="segmented" aria-label="Filter incidents">
      {(Object.keys(FILTERS) as Filter[]).map((name) => (
        <button key={name} type="button" className="btn" aria-pressed={value === name} onClick={() => onChange(name)}>
          {name}
        </button>
      ))}
    </fieldset>
  );
}

function IncidentTable({ incidents, filter }: Readonly<{ incidents: Incident[]; filter: Filter }>) {
  const teams = useTeams();
  const [team, setTeam] = useState('');
  const shown = incidents.filter((i) => FILTERS[filter](i) && (!team || i.owning_team_id === team));

  return (
    <>
      {teams.length > 0 && (
        <div className="toolbar">
          <span className="lab">{filter === 'All' ? 'ALL INCIDENTS' : `${filter.toUpperCase()} INCIDENTS`}</span>
          <label>
            Team{' '}
            <select value={team} onChange={(e) => setTeam(e.target.value)}>
              <option value="">All teams</option>
              {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </label>
        </div>
      )}
      <div className="frame scroll">
        <table className="tbl" style={{ minWidth: 900 }}>
          <thead>
            <tr>
              <th scope="col">ID</th>
              <th scope="col">Alert</th>
              <th scope="col">Service</th>
              <th scope="col">Team</th>
              <th scope="col">Blast radius</th>
              <th scope="col">Draft check</th>
              <th scope="col">Review</th>
              <th scope="col">Fired</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((incident) => {
              const state = draftState(incident);
              const final = isFinal(incident);
              return (
                <tr key={incident.id}>
                  <td className="m">{incident.id}</td>
                  <td>
                    <Link className="row-title" to={`/admin/incidents/${encodeURIComponent(incident.id)}`}>{incident.title}</Link>
                  </td>
                  <td className="m">{incident.service_name ?? incident.alert_service_id ?? '—'}</td>
                  <td>{teamName(teams, incident.owning_team_id)}</td>
                  <td className="m">{incident.blast_radius.length} services</td>
                  <td><Status tone={state.tone}>{state.label}</Status></td>
                  <td><Status tone={final ? 'ink' : 'hot'}>{final ? 'Final' : 'Open'}</Status></td>
                  <td className="m" style={{ color: 'var(--soft)', whiteSpace: 'nowrap' }}>
                    <time dateTime={incident.created_at} title={new Date(incident.created_at).toLocaleString()}>{ago(incident.created_at)}</time>
                  </td>
                </tr>
              );
            })}
            {shown.length === 0 && (
              <tr><td colSpan={8} style={{ color: 'var(--soft)' }}>Nothing matches this filter.</td></tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="lab" style={{ marginTop: 14 }}>
        <b>SHOWING {shown.length} OF {incidents.length} INCIDENTS</b> &nbsp; OPEN A ROW TO CHECK THE CLAIMS AND SIGN IT OFF
      </p>
    </>
  );
}

export default function IncidentsPage() {
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [filter, setFilter] = useState<Filter>('All');

  useEffect(() => {
    let active = true;
    fetchIncidents()
      .then(({ incidents: result }) => {
        if (!active) return;
        setIncidents(result);
        setLoading(false);
      })
      .catch(() => {
        if (!active) return;
        setError(true);
        setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const hasRows = !loading && !error && incidents.length > 0;
  return (
    <section>
      <PageHead kicker="ADMIN / INCIDENTS" title="Incidents">
        {hasRows && <Filters value={filter} onChange={setFilter} />}
      </PageHead>
      {loading && <p role="status">Loading incidents…</p>}
      {error && <p className="error" role="alert">Could not load incidents.</p>}
      {!loading && !error && incidents.length === 0 && (
        <div className="plate">
          <EmptyState title="All quiet inside the perimeter." subtitle="No incidents have been recorded." />
        </div>
      )}
      {hasRows && (
        <>
          <StatStrip
            cells={[
              { label: 'TOTAL', value: incidents.length },
              { label: 'OPEN', value: incidents.filter(FILTERS.Open).length },
              { label: 'FLAGGED', value: incidents.filter(FILTERS.Flagged).length, flag: true },
              { label: 'FINAL', value: incidents.filter(isFinal).length },
            ]}
          />
          <IncidentTable incidents={incidents} filter={filter} />
        </>
      )}
    </section>
  );
}
