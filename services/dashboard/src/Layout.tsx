import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from './auth/AuthContext';
import { homeFor } from './auth/RequireRole';
import { Mark } from './components/art';
import { ThemeToggle } from './theme';

const NAV = {
  admin: [
    ['/admin/incidents', 'Incidents'],
    ['/admin/services', 'Services'],
    ['/admin/on-call', 'On-call'],
    ['/admin/directory', 'Team directory'],
    ['/admin/evaluation', 'Evaluation'],
  ],
  team_member: [
    ['/team', 'My incidents'],
    ['/team/services', 'My services'],
    ['/team/on-call', 'On-call'],
  ],
} as const;

/** "INCIDENTS / INC-0148 / REVIEW" from the current path, for the top bar. */
function trail(pathname: string): string {
  const parts = pathname.split('/').filter(Boolean).slice(1).map(decodeURIComponent);
  return (parts.length ? parts : ['home']).join(' / ').replace(/-/g, ' ').toUpperCase();
}

export default function Layout() {
  const auth = useAuth();
  const { pathname } = useLocation();
  if (!auth.role) return <div className="content"><Outlet /></div>;

  const roleName = auth.role === 'admin' ? 'ADMIN' : 'TEAM MEMBER';
  return (
    <div className="app">
      <aside className="app-side">
        <div>
          <Link className="brand app-brand" to={homeFor(auth.role)}>
            <Mark />
            <span className="wm" style={{ fontSize: 13 }}>PERIMETER</span>
          </Link>
          <div className="lab" style={{ padding: '20px 20px 10px' }}>WORKSPACE</div>
          <nav aria-label="Primary" className="app-nav">
            {NAV[auth.role].map(([to, label]) => (
              <NavLink key={to} to={to} end={to === '/team'}>
                <span className="app-nav-mark" aria-hidden="true" />
                {label}
              </NavLink>
            ))}
          </nav>
        </div>
        <div className="app-side-foot">
          <div className="haz" style={{ height: 12, marginBottom: 16 }} />
          <div className="mono" style={{ fontSize: 11, lineHeight: '18px', letterSpacing: '.1em', color: 'var(--soft)' }}>
            MODE: SELF-HOSTED<br />STORE: POSTGRES 16
          </div>
        </div>
      </aside>
      <div style={{ minWidth: 0 }}>
        <header className="app-top">
          <span className="lab"><b>{trail(pathname)}</b></span>
          <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
            <ThemeToggle compact />
            <span className="chip">{roleName}</span>
            <button type="button" className="btn" style={{ height: 36 }} onClick={auth.logout}>Sign out</button>
          </div>
        </header>
        <div className="content"><Outlet /></div>
      </div>
    </div>
  );
}
