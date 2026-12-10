import { useEffect, useState } from 'react';
import { fetchTeamMembers, fetchTeams, type Team, type TeamMember } from '../api/directory';
import { Avatar, PageHead, StatStrip, Status } from '../components/ui';

type Rota = Array<{ team: Team; members: TeamMember[] }>;

const RULES = [
  ['The owning team first', 'People who own the affected service are considered before anyone else.'],
  ['Nobody on leave', 'Anyone marked on leave is left out of the scoring.'],
  ['A pair where possible', 'One senior to lead and one investigator to dig in, with fallbacks when a team is short.'],
];

function availability(member: TeamMember) {
  if (member.is_on_leave) return { tone: 'pending', label: 'On leave' } as const;
  if (member.on_call_status) return { tone: 'hot', label: 'On call' } as const;
  return { tone: 'ink', label: 'Off shift' } as const;
}

export default function OnCallPage() {
  const [rota, setRota] = useState<Rota | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    let active = true;
    fetchTeams()
      .then(({ teams }) =>
        Promise.all(teams.map(async (team) => ({ team, members: (await fetchTeamMembers(team.id)).members }))),
      )
      .then((result) => {
        if (active) setRota(result);
      })
      .catch(() => {
        if (active) setError(true);
      });
    return () => {
      active = false;
    };
  }, []);

  const everyone = rota?.flatMap(({ members }) => members) ?? [];
  return (
    <section>
      <PageHead
        kicker="WORKSPACE / ON-CALL"
        title="On-call routing"
        lead="Who is on call, off shift or away, as recorded in the team directory."
      />
      <div className="hazard-note">
        <p className="lab">PAGING</p>
        <p>
          <strong>Perimeter pages responders on Telegram when a new incident opens.</strong>{' '}
          The router picks them from this directory. A page is recorded as skipped if the bot token or a numeric chat ID
          is missing.
        </p>
      </div>
      {!rota && !error && <output className="line">Loading the rota…</output>}
      {error && <p className="error" role="alert">Could not load the rota.</p>}
      {rota && (
        <>
          <StatStrip
            cells={[
              { label: 'ON CALL NOW', value: everyone.filter((m) => !m.is_on_leave && m.on_call_status).length },
              { label: 'OFF SHIFT', value: everyone.filter((m) => !m.is_on_leave && !m.on_call_status).length },
              { label: 'ON LEAVE', value: everyone.filter((m) => m.is_on_leave).length },
            ]}
          />
          <div className="columns">
            {rota.map(({ team, members }) => (
              <section key={team.id} className="card flush queue">
                <div className="win-b"><i /><i /><i /><h2 className="lab" style={{ marginLeft: 12 }}>{team.name}</h2></div>
                {members.length === 0 && <p style={{ padding: 20, color: 'var(--soft)' }}>No members registered.</p>}
                <ul className="roster">
                  {members.map((member) => {
                    const state = availability(member);
                    return (
                      <li key={member.user_id}>
                        <div className="person">
                          <Avatar name={member.name} />
                          <div>
                            <p className="h4">{member.name}</p>
                            <p className="lab">{member.seniority}</p>
                          </div>
                        </div>
                        <Status tone={state.tone}>{state.label}</Status>
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}
          </div>
        </>
      )}
      <p className="lab" style={{ marginTop: 56, marginBottom: 4 }}>HOW THE ROUTER PICKS</p>
      <ol className="ranked">
        {RULES.map(([title, text], i) => (
          <li key={title}>
            <span className="display">{i + 1}</span>
            <div>
              <h3 className="h4">{title}</h3>
              <p className="body">{text}</p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
