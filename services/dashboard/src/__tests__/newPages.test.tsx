import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';
import { AuthProvider } from '../auth/AuthContext';

const json = (body: unknown) =>
  Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }));

const renderAt = (path: string, role?: 'admin' | 'team_member') => {
  if (role) sessionStorage.setItem('perimeter.session', JSON.stringify({ token: 't', role }));
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
};

afterEach(() => vi.unstubAllGlobals());

it('serves the public home page with the site navigation and a way to sign in', async () => {
  renderAt('/');
  expect(await screen.findByRole('heading', { level: 1, name: /every alert, traced to its edge/i })).toBeInTheDocument();
  const nav = screen.getByRole('navigation', { name: 'Primary' });
  for (const name of ['Product', 'Architecture', 'Security', 'Docs', 'Self-host', 'Open source']) {
    expect(within(nav).getByRole('link', { name })).toBeInTheDocument();
  }
  expect(screen.getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/login');
});

it.each([
  ['/product', /from alert to/i],
  ['/architecture', /everything runs/i],
  ['/security', /your telemetry/i],
  ['/docs', /quickstart/i],
  ['/self-host', /three ways to/i],
  ['/open-source', /built in/i],
])('serves the public page at %s', async (path, heading) => {
  renderAt(path);
  expect(await screen.findByRole('heading', { level: 1, name: heading })).toBeInTheDocument();
});

it('toggles the theme and remembers it', async () => {
  const store = new Map<string, string>();
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => store.set(key, value),
    removeItem: (key: string) => store.delete(key),
  });
  renderAt('/');
  const toggle = await screen.findByRole('button', { name: /toggle light and dark theme/i });
  expect(toggle).toHaveTextContent('LIGHT');
  toggle.click();
  expect(await screen.findByText('DARK')).toBeInTheDocument();
  expect(localStorage.getItem('perimeter.theme')).toBe('dark');
  expect(document.documentElement.dataset.theme).toBe('dark');
});

it('shows each service with its state taken from open incidents', async () => {
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    if (url.endsWith('/api/v1/services')) {
      return json({ services: [
        { id: 'checkout-service', name: 'Checkout', owning_team_id: 'team-payments', tier: 'high' },
        { id: 'recommendation-engine', name: 'Recs', owning_team_id: 'team-core', tier: 'low' },
      ] });
    }
    if (url.endsWith('/api/v1/incidents')) {
      return json({ incidents: [{ id: 'i1', status: 'open', finalized_at: null, alert_service_id: 'checkout-service', blast_radius: ['checkout-service'], root_cause_draft: null, reviewed_draft: null }] });
    }
    return json({ teams: [{ id: 'team-payments', name: 'Payments', description: null }] });
  }));
  renderAt('/admin/services', 'admin');
  expect(await screen.findByRole('cell', { name: 'Alerted' })).toBeInTheDocument();
  expect(screen.getByRole('cell', { name: 'No open incident' })).toBeInTheDocument();
});

it('lists the rota for a team member and says how paging works', async () => {
  vi.stubGlobal('fetch', vi.fn((url: string) =>
    url.endsWith('/members')
      ? json({ members: [{ user_id: '100101', name: 'Dev Dave', seniority: 'mid', skills: [], on_call_status: true, is_on_leave: true }] })
      : json({ teams: [{ id: 'team-payments', name: 'Payments', description: null }] }),
  ));
  renderAt('/team/on-call', 'team_member');
  expect(await screen.findByText('Dev Dave')).toBeInTheDocument();
  expect(screen.getByText('On leave')).toBeInTheDocument();
  expect(screen.getByText(/pages responders on Telegram when a new incident opens/i)).toBeInTheDocument();
  expect(screen.queryByText(/does not page anyone/i)).not.toBeInTheDocument();
});
