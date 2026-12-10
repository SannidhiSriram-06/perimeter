import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { fetchIncidents, parseIncidentDetails, type Incident, type ParsedIncidentDetails } from '../../api/incidents';
import BlastQuadrant from '../../components/BlastQuadrant';
import { isFinal, reportState } from '../../components/reportState';
import { MockDataWarning, PostmortemList, Status, teamName, UncheckedNote, useTeams } from '../../components/ui';

function BlastRadius({ incident, details }: Readonly<{ incident: Incident; details: ParsedIncidentDetails }>) {
  const services = incident.blast_radius;
  const path = details.hypothesis?.cascade_path ?? [];
  const root = details.hypothesis?.root_cause_service;
  // Services on the suggested cascade come first so the list reads from the root cause outwards.
  const ordered = [...new Set([...path.filter((s) => services.includes(s)), ...services])];
  return (
    <section className="card panel">
      <h2 className="lab" style={{ marginBottom: 16 }}>{`Blast radius · ${services.length} services`}</h2>
      {ordered.length > 0 ? (
        <>
          <BlastQuadrant services={ordered} origin={incident.alert_service_id} root={root} path={path} />
          <ul className="chips" aria-label="Services in the blast radius" style={{ marginTop: 20 }}>
            {ordered.map((name) => (
              <li key={name}><span className={name === root ? 'chip sg' : 'chip'}>{name}</span></li>
            ))}
          </ul>
        </>
      ) : <p>No blast radius recorded.</p>}
    </section>
  );
}

function ValidatorSummary({ details }: Readonly<{ details: ParsedIncidentDetails }>) {
  const confirmed = details.claims.filter((claim) => claim.supported).length;
  return (
    <section className="card">
      <h2 className="lab" style={{ marginBottom: 8 }}>Validator summary</h2>
      <div className="rows">
        <div><b>Claims checked</b><span>{details.claims.length}</span></div>
        <div><b>Confirmed</b><span>{confirmed}</span></div>
        <div><b>Not confirmed</b><span>{details.claims.length - confirmed}</span></div>
        <div><b>Draft rules</b><span>{details.issues.length === 0 ? 'No warnings' : `${details.issues.length} warning${details.issues.length === 1 ? '' : 's'}`}</span></div>
      </div>
    </section>
  );
}

function Hypothesis({ details }: Readonly<{ details: ParsedIncidentDetails }>) {
  const { hypothesis } = details;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Hypothesis</h2>
        <p>Drafted by Perimeter</p>
      </div>
      {hypothesis ? (
        <>
          {hypothesis.summary && <p className="lead" style={{ margin: '0 0 18px' }}>{hypothesis.summary}</p>}
          <p className="mono">Root cause service: {hypothesis.root_cause_service ?? 'Not specified'}</p>
          <p className="mono">Cascade path: {hypothesis.cascade_path?.join(' → ') || 'Not specified'}</p>
          <p className="mono">Confidence: {hypothesis.confidence ?? 'Not specified'}</p>
        </>
      ) : <p>No hypothesis is available.</p>}
    </section>
  );
}

function Findings({ details }: Readonly<{ details: ParsedIncidentDetails }>) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>Findings and evidence</h2>
        <p>Each claim is checked against the evidence</p>
      </div>
      {details.claims.length > 0 ? (
        <div className="scroll">
          <table style={{ minWidth: 560 }}>
            <thead>
              <tr>
                <th scope="col">Finding</th>
                <th scope="col">Checked against</th>
                <th scope="col">Result</th>
              </tr>
            </thead>
            <tbody>
              {details.claims.map((claim) => (
                <tr key={claim.id} className={claim.supported ? undefined : 'flagged'}>
                  <td>
                    <span>{claim.rendered_text}</span>
                    <span className="sub mono">{claim.type} ({claim.id})</span>
                    {!claim.supported && (
                      <span className="reason">Unsupported: {claim.reasons.join('; ') || 'No reason provided.'}</span>
                    )}
                  </td>
                  <td className="mono">Evidence: {claim.evidence_ids.length > 0 ? claim.evidence_ids.join(', ') : 'None cited'}</td>
                  <td>
                    <Status tone={claim.supported ? 'ok' : 'warn'}>{claim.supported ? 'Confirmed' : 'Not confirmed'}</Status>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p>No validated claims are available.</p>}
      {details.issues.length > 0 && (
        <>
          <h3 style={{ marginTop: 22 }}>Validator warnings</h3>
          <ul className="flags">
            {details.issues.map((issue, index) => <li key={`${issue.rule}-${index}`}>{issue.message}</li>)}
          </ul>
        </>
      )}
    </section>
  );
}

function Postmortem({ details }: Readonly<{ details: ParsedIncidentDetails }>) {
  const { postmortem } = details;
  return (
    <section className="card">
      <div className="card-head"><h2>Postmortem draft</h2></div>
      {postmortem ? (
        <div className="stack tight">
          {postmortem.summary && <p>{postmortem.summary}</p>}
          {postmortem.impact && <p>Impact: {postmortem.impact}</p>}
          <PostmortemList title="Contributing factors" items={postmortem.contributing_factors} />
          <PostmortemList title="Next steps" items={postmortem.next_steps} />
          <UncheckedNote />
        </div>
      ) : <p>No postmortem is available.</p>}
    </section>
  );
}

const PAGE_STATES = {
  sent: { tone: 'ok', label: 'Message sent' },
  failed: { tone: 'warn', label: 'Delivery failed' },
  skipped: { tone: 'pending', label: 'Not sent' },
} as const;

function Paged({ pages = [] }: Readonly<{ pages?: Incident['pages'] }>) {
  return (
    <section className="card">
      <h2 className="eyebrow">Paged on Telegram</h2>
      {pages.length === 0 ? <p className="muted">Nobody has been paged.</p> : (
        <ul className="rows">
          {pages.map((page, i) => (
            <li key={`${page.name}-${i}`} className="split">
              <div>
                <span>{page.name}</span>
                <span className="sub muted">{page.role}</span>
              </div>
              <Status tone={PAGE_STATES[page.status].tone}>{PAGE_STATES[page.status].label}</Status>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Rail({ incident, details }: Readonly<{ incident: Incident; details: ParsedIncidentDetails }>) {
  const teams = useTeams();
  const when = (value: string) => new Date(value).toLocaleString();
  return (
    <aside className="side stack">
      <BlastRadius incident={incident} details={details} />
      {details.status !== 'none' && <ValidatorSummary details={details} />}
      <section className="card">
        <h2 className="eyebrow">Details</h2>
        <dl>
          <div><dt>Owning team</dt><dd>{teamName(teams, incident.owning_team_id)}</dd></div>
          <div><dt>Affected services</dt><dd>{incident.blast_radius.length}</dd></div>
          <div><dt>Reviewer</dt><dd>{incident.reviewed_by ?? 'Not yet reviewed'}</dd></div>
        </dl>
      </section>
      <section className="card">
        <h2 className="eyebrow">Trail</h2>
        <dl>
          <div><dt>Incident created</dt><dd>{when(incident.created_at)}</dd></div>
          {incident.resolved_at && <div><dt>Alert resolved</dt><dd>{when(incident.resolved_at)}</dd></div>}
          {incident.reviewed_at && <div><dt>Last edited</dt><dd>{when(incident.reviewed_at)}</dd></div>}
          {incident.finalized_at && <div><dt>Finalized</dt><dd>{when(incident.finalized_at)}</dd></div>}
        </dl>
      </section>
      <Paged pages={incident.pages} />
    </aside>
  );
}

function IncidentContent({ incident }: Readonly<{ incident: Incident }>) {
  const details = parseIncidentDetails(incident);
  const state = reportState(incident);
  const unconfirmed = details.claims.filter((claim) => !claim.supported).length;

  return (
    <>
      <header className="page-head">
        <div>
          <p className="lab">
            <Link to="/admin/incidents">Incidents</Link> &nbsp;/&nbsp; {incident.id}
          </p>
          <h1 className="display page-title">{incident.title}</h1>
          <p className="meta">
            <Status tone={state.tone}>{state.label}</Status>
            <span className="lab">Origin: {incident.service_name ?? incident.alert_service_id ?? 'unknown'}</span>
            <span className="lab">Created {new Date(incident.created_at).toLocaleString()}</span>
          </p>
        </div>
        <div aria-label="Incident actions" data-testid="incident-actions-slot">
          <Link className="button primary" to={`/admin/incidents/${encodeURIComponent(incident.id)}/review`}>
            {isFinal(incident) ? 'Open review' : 'Edit and finalize'}
          </Link>
        </div>
      </header>

      <MockDataWarning source={incident.telemetry_source} />

      {details.status === 'flagged' && (
        <div role="alert" className="banner">
          <strong>This draft is flagged.</strong>
          {unconfirmed > 0 && `${unconfirmed} of ${details.claims.length} findings could not be confirmed. `}
          Review its unsupported claims and validator warnings before relying on it.
        </div>
      )}

      <div className="columns">
        <div className="main stack">
          {details.status === 'none' ? (
            <p className="dashed">No draft is available for this incident.</p>
          ) : (
            <>
              <Hypothesis details={details} />
              <Findings details={details} />
              <Postmortem details={details} />
            </>
          )}
        </div>
        <Rail incident={incident} details={details} />
      </div>
    </>
  );
}

export default function IncidentDetail() {
  const { id } = useParams();
  const [incident, setIncident] = useState<Incident | null>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'missing' | 'error'>('loading');

  useEffect(() => {
    let active = true;
    fetchIncidents()
      .then(({ incidents }) => {
        if (!active) return;
        const found = incidents.find((item) => item.id === id) ?? null;
        setIncident(found);
        setState(found ? 'ready' : 'missing');
      })
      .catch(() => {
        if (!active) return;
        setState('error');
      });

    return () => {
      active = false;
    };
  }, [id]);

  return (
    <section>
      {state !== 'ready' && <p className="crumb"><Link to="/admin/incidents">← Back to incidents</Link></p>}
      {state === 'loading' && <p role="status">Loading incident…</p>}
      {state === 'error' && <p className="error" role="alert">Could not load the incident.</p>}
      {state === 'missing' && <p>Incident not found.</p>}
      {state === 'ready' && incident && <IncidentContent incident={incident} />}
    </section>
  );
}
