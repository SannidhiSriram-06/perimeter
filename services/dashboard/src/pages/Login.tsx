import { useState, type FormEvent } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { homeFor } from '../auth/RequireRole';
import SignInArt from '../components/signInArt';
import { ThemeToggle } from '../theme';

export default function Login() {
  const auth = useAuth();
  const navigate = useNavigate();
  const [id, setId] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (auth.isAuthenticated && auth.role) return <Navigate to={homeFor(auth.role)} replace />;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      navigate(homeFor(await auth.login(id.trim(), password)), { replace: true });
    } catch {
      // Same message for every failure so an ID is never confirmed or denied.
      setError('Invalid credentials');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid-r signin" style={{ display: 'grid', gridTemplateColumns: 'minmax(0,7fr) minmax(0,5fr)', minHeight: '100vh' }}>
      <SignInArt />
      <main className="signin-form">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span className="lab">ACCESS</span>
          <ThemeToggle />
        </div>
        <div>
          <div className="lab">SIGN IN</div>
          <h1 className="display" style={{ fontSize: 64, marginTop: 16, lineHeight: 0.95 }}>Welcome back.</h1>
          <p className="body" style={{ marginTop: 16 }}>Sign in with your team ID to review incidents.</p>
          <form onSubmit={onSubmit} aria-label="Sign in" className="signin-fields">
            <div>
              <label className="lab" htmlFor="uid">User ID</label>
              <input
                id="uid"
                value={id}
                onChange={(e) => setId(e.target.value)}
                inputMode="numeric"
                autoComplete="username"
                placeholder="5 or 6 digits"
                required
              />
            </div>
            <div>
              <label className="lab" htmlFor="pw">Password</label>
              <input
                id="pw"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                placeholder="Password"
                required
              />
            </div>
            {error && <p role="alert" className="signin-error">{error}</p>}
            <button type="submit" className="btn btn-i btn-l" disabled={busy} style={{ marginTop: 8 }}>
              {busy ? 'Signing in…' : 'Sign in'}
              <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" style={{ flex: 'none' }}>
                <path d="M2 8h11M9 4l4 4-4 4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="square" />
              </svg>
            </button>
          </form>
          <p className="lab" style={{ marginTop: 20, letterSpacing: '.06em', textTransform: 'none' }}>
            No ID yet, or locked out? Ask an admin on your team.
          </p>
        </div>
        <div className="lab">MODE: SELF-HOSTED &nbsp;·&nbsp; SESSIONS EXPIRE AFTER 8 HOURS</div>
      </main>
    </div>
  );
}
