import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import DirectoryPage from '../pages/admin/DirectoryPage';
import IncidentDetail from '../pages/admin/IncidentDetail';
import ReviewPage from '../pages/admin/ReviewPage';
import IncidentDetailPanel from '../pages/team/IncidentDetailPanel';
import type { Incident } from '../api/incidents';

const incident = (overrides: Partial<Incident> = {}): Incident => ({
  id: 'incident-1',
  title: 'Checkout latency',
  status: 'open',
  alert_service_id: 'checkout-service',
  blast_radius: ['checkout-service'],
  root_cause_draft: JSON.stringify({
    status: 'ok',
    draft: { hypothesis: { summary: 'Gateway timed out.' }, postmortem: { next_steps: ['Tune retries'] } },
    validation: { claims: [], issues: [], timeline_warnings: [] },
  }),
  reviewed_draft: null,
  reviewed_by: null,
  reviewed_at: null,
  finalized_at: null,
  created_at: '2026-11-19T10:00:00.000Z',
  service_name: 'Checkout Service',
  owning_team_id: 'team-payments',
  ...overrides,
});

const json = (body: unknown) =>
  Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }));

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const showDetail = async (overrides: Partial<Incident>) => {
  fetchMock.mockImplementation((url: string) =>
    url.endsWith('/api/v1/incidents') ? json({ incidents: [incident(overrides)] }) : json({ teams: [] }),
  );
  render(
    <MemoryRouter initialEntries={['/admin/incidents/incident-1']}>
      <Routes>
        <Route path="/admin/incidents/:id" element={<IncidentDetail />} />
      </Routes>
    </MemoryRouter>,
  );
  await screen.findByRole('heading', { name: 'Checkout latency' });
};

it('shows who was paged, how it went, and when the alert resolved', async () => {
  await showDetail({
    resolved_at: '2026-11-19T11:00:00.000Z',
    telemetry_source: 'live',
    pages: [
      { name: 'Sara Senior', role: 'Primary Responder (Lead)', status: 'sent' },
      { name: 'Dev Dave', role: 'Secondary Responder', status: 'skipped' },
    ],
  });
  expect(screen.getByText('Sara Senior')).toBeInTheDocument();
  expect(screen.getByText('Message sent')).toBeInTheDocument();
  expect(screen.getByText('Not sent')).toBeInTheDocument();
  expect(screen.getByText('Alert resolved')).toBeInTheDocument();
  expect(screen.queryByText(/mock sample data/i)).not.toBeInTheDocument();
  expect(screen.getByText(/not fact-checked/i)).toBeInTheDocument();
});

it('warns when the incident was built from mock data', async () => {
  await showDetail({ telemetry_source: 'mock', pages: [] });
  expect(screen.getByText(/mock sample data/i)).toBeInTheDocument();
  expect(screen.getByText('Nobody has been paged.')).toBeInTheDocument();
});

it('warns the team view about mock data too', () => {
  render(<IncidentDetailPanel incident={incident({ telemetry_source: 'mock' })} draft={null} />);
  expect(screen.getByText(/mock sample data/i)).toBeInTheDocument();
});

it('warns on the review page, where the report gets finalized', async () => {
  fetchMock.mockImplementation(() => json({ incidents: [incident({ telemetry_source: 'mock' })] }));
  render(
    <MemoryRouter initialEntries={['/admin/incidents/incident-1/review']}>
      <Routes>
        <Route path="/admin/incidents/:id/review" element={<ReviewPage />} />
      </Routes>
    </MemoryRouter>,
  );
  expect(await screen.findByText(/mock sample data/i)).toBeInTheDocument();
});

it('lets an admin set a member\'s Telegram chat ID', async () => {
  const member = { user_id: '100101', name: 'Dev Dave', seniority: 'mid', skills: [], on_call_status: true, is_on_leave: false, telegram_chat_id: 'chat_101' };
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    if (url.endsWith('/api/v1/teams')) return json({ teams: [{ id: 'team-payments', name: 'Payments', description: null }] });
    if (url.includes('/members/100101/status')) return json({ member: { ...member, ...JSON.parse(String(init?.body)) } });
    return json({ members: [member] });
  });
  render(<MemoryRouter><DirectoryPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
  const input = screen.getByLabelText(/telegram chat id/i) as HTMLInputElement;
  expect(input.value).toBe(''); // the seed placeholder is not a real chat ID
  fireEvent.change(input, { target: { value: '555001' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
  await waitFor(() => {
    const patch = fetchMock.mock.calls.find(([url]) => String(url).includes('/status'));
    expect(JSON.parse(String(patch?.[1]?.body)).telegram_chat_id).toBe('555001');
  });
});
