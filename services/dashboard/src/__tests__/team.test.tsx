import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TeamPage from '../pages/team/TeamPage';

const jsonResponse = (status: number, body: unknown) =>
  Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    })
  );

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const sampleServices = {
  services: [
    {
      id: 'checkout-service',
      name: 'Checkout Service',
      owning_team_id: 'team-payments',
      tier: 'high',
    },
    {
      id: 'payment-gateway',
      name: 'Payment Gateway',
      owning_team_id: 'team-payments',
      tier: 'critical',
    },
  ],
};

const sampleIncidents = {
  incidents: [
    {
      id: 'inc-001',
      title: 'CheckoutServiceHighLatency on checkout-service',
      status: 'open',
      alert_service_id: 'checkout-service',
      service_name: 'Checkout Service',
      owning_team_id: 'team-payments',
      blast_radius: ['checkout-service', 'payment-gateway', 'bank-network'],
      root_cause_draft: JSON.stringify({
        status: 'flagged',
        draft: {
          hypothesis: {
            root_cause_service: 'bank-network',
            cascade_path: ['checkout-service', 'payment-gateway', 'bank-network'],
            summary: 'bank-network timed out after 4000ms causing payment gateway failures.',
            confidence: 'medium',
          },
          claims: [
            {
              id: 'c1',
              type: 'causal_edge',
              text: 'unverified model text 1',
              evidence_ids: ['edge-2'],
            },
            {
              id: 'c2',
              type: 'timestamp',
              text: 'unverified model text 2',
              evidence_ids: ['log-bn-01'],
            },
          ],
          postmortem: {
            summary: 'Checkout requests failed due to bank network timeout.',
            impact: 'Payments delayed by 2 minutes.',
            contributing_factors: ['Third-party banking gateway latency'],
            next_steps: ['Improve retry handling and circuit breaker'],
          },
        },
        validation: {
          claims: [
            {
              id: 'c1',
              supported: true,
              reasons: [],
              rendered_text: 'payment-gateway calls bank-network (verified edge-2)',
            },
            {
              id: 'c2',
              supported: false,
              reasons: ['Timestamp outside 15m alert window'],
              rendered_text: 'Latency degradation initiated at 15:42:00 UTC (log-bn-01)',
            },
          ],
          issues: [],
          timeline_warnings: [],
        },
      }),
      created_at: '2026-11-13T10:00:00.000Z',
    },
    {
      id: 'inc-002',
      title: 'PaymentGatewayFailure on payment-gateway',
      status: 'final',
      alert_service_id: 'payment-gateway',
      service_name: 'Payment Gateway',
      owning_team_id: 'team-payments',
      blast_radius: ['payment-gateway'],
      root_cause_draft: JSON.stringify({
        status: 'ok',
        draft: {
          hypothesis: {
            root_cause_service: 'payment-gateway',
            cascade_path: ['payment-gateway'],
            summary: 'Gateway pool exhaustion.',
            confidence: 'high',
          },
          claims: [],
        },
        validation: { claims: [] },
      }),
      created_at: '2026-11-13T09:30:00.000Z',
    },
  ],
};

function renderTeamPage() {
  return render(
    <MemoryRouter>
      <TeamPage />
    </MemoryRouter>
  );
}

function mockTeamApis() {
  fetchMock.mockImplementation((url: string) => {
    if (url.includes('/api/v1/services')) return jsonResponse(200, sampleServices);
    if (url.includes('/api/v1/incidents')) return jsonResponse(200, sampleIncidents);
    return jsonResponse(404, {});
  });
}

describe('TeamPage (/team)', () => {
  it('1. Team services render correctly', async () => {
    mockTeamApis();

    renderTeamPage();

    const checkoutCard = await screen.findByTestId('service-card-checkout-service');
    expect(checkoutCard).toHaveTextContent('Checkout Service');
    expect(checkoutCard).toHaveTextContent('high');

    const paymentCard = screen.getByTestId('service-card-payment-gateway');
    expect(paymentCard).toHaveTextContent('Payment Gateway');
    expect(paymentCard).toHaveTextContent('critical');
  });

  it('2. Team incidents render correctly', async () => {
    mockTeamApis();

    renderTeamPage();

    expect(await screen.findByTestId('incident-item-inc-001')).toHaveTextContent('CheckoutServiceHighLatency on checkout-service');
    expect(screen.getByTestId('incident-item-inc-002')).toHaveTextContent('PaymentGatewayFailure on payment-gateway');
    expect(screen.getByText('open')).toBeInTheDocument();
    expect(screen.getByText('final')).toBeInTheDocument();
  });

  it('3. Incident selection shows details', async () => {
    mockTeamApis();

    renderTeamPage();

    // Default first incident details
    expect((await screen.findAllByText(/bank-network timed out after 4000ms/)).length).toBeGreaterThan(0);
    expect(screen.getAllByText('medium').length).toBeGreaterThan(0);
    expect(screen.getByRole('list', { name: 'Cascade path' })).toHaveTextContent(/checkout-service.*payment-gateway.*bank-network/);

    // Click second incident
    const secondCard = screen.getByTestId('incident-item-inc-002');
    await userEvent.click(secondCard);

    // Shows second incident details
    expect(await screen.findByText(/Gateway pool exhaustion/)).toBeInTheDocument();
  });

  it('4. Blast radius renders', async () => {
    mockTeamApis();

    renderTeamPage();

    expect(await screen.findByText('Blast Radius (3 services)')).toBeInTheDocument();
    expect(screen.getAllByText('checkout-service').length).toBeGreaterThan(0);
    expect(screen.getAllByText('payment-gateway').length).toBeGreaterThan(0);
    expect(screen.getAllByText('bank-network').length).toBeGreaterThan(0);
  });

  it('5. Flagged drafts are clearly marked', async () => {
    mockTeamApis();

    renderTeamPage();

    expect(await screen.findByText('Flagged for review')).toBeInTheDocument();
    expect(screen.getByText('Checked')).toBeInTheDocument();
  });

  it('6. Unsupported claims show rendered_text from validation and reason', async () => {
    mockTeamApis();

    renderTeamPage();

    // Audit N-04: Show rendered_text from validation result, not model text
    expect(await screen.findByText('payment-gateway calls bank-network (verified edge-2)')).toBeInTheDocument();
    expect(screen.getByText('Latency degradation initiated at 15:42:00 UTC (log-bn-01)')).toBeInTheDocument();
    expect(screen.queryByText('unverified model text 1')).not.toBeInTheDocument();

    expect(screen.getByText('Not confirmed')).toBeInTheDocument();
    expect(screen.getByText(/Timestamp outside 15m alert window/)).toBeInTheDocument();
    expect(screen.getByText('Confirmed')).toBeInTheDocument();
  });

  it('7. Loading state', async () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));

    renderTeamPage();

    expect(screen.getByRole('status')).toHaveTextContent('Loading team dashboard...');
  });

  it('8. Empty state', async () => {
    fetchMock.mockImplementation((url: string) => {
      if (url.includes('/api/v1/services')) return jsonResponse(200, { services: [] });
      if (url.includes('/api/v1/incidents')) return jsonResponse(200, { incidents: [] });
      return jsonResponse(404, {});
    });

    renderTeamPage();

    expect(await screen.findByText('No services owned by your team.')).toBeInTheDocument();
    expect(screen.getByText('No incidents found')).toBeInTheDocument();
  });

  it('9. Error state', async () => {
    fetchMock.mockImplementation(() => Promise.reject(new Error('Network connection failed')));

    renderTeamPage();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Network connection failed');
  });

  it('10. Team-scoping banner is displayed', async () => {
    fetchMock.mockImplementation((url: string) => {
      if (url.includes('/api/v1/services')) return jsonResponse(200, sampleServices);
      if (url.includes('/api/v1/incidents')) return jsonResponse(200, sampleIncidents);
      return jsonResponse(404, {});
    });

    renderTeamPage();

    expect(
      await screen.findByText('This dashboard shows only the services and incidents owned by your team.')
    ).toBeInTheDocument();
  });

  it('11. Finalized incident is read-only while open incident shows draft edit form', async () => {
    mockTeamApis();

    renderTeamPage();

    await screen.findByTestId('service-card-checkout-service');

    // Open incident inc-001 exposes edit controls
    expect(screen.getByLabelText('Summary')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled();

    // Switching to finalized incident inc-002 shows read-only state without edit form inputs
    await userEvent.click(screen.getByTestId('incident-item-inc-002'));
    expect(await screen.findByText(/This incident is final and read-only/i)).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save changes' })).not.toBeInTheDocument();
  });

  it('12. Team member can edit and save own-team open incident draft', async () => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.includes('/api/v1/services')) return jsonResponse(200, sampleServices);
      if (url.includes('/api/v1/incidents/inc-001/draft') && init?.method === 'PATCH') {
        const body = JSON.parse(String(init.body));
        expect(body).toEqual({
          hypothesis: { summary: 'Team reviewed: bank-network timeout verified.' },
        });
        const updated = {
          ...sampleIncidents.incidents[0],
          reviewed_draft: {
            hypothesis: {
              ...JSON.parse(sampleIncidents.incidents[0].root_cause_draft).draft.hypothesis,
              summary: 'Team reviewed: bank-network timeout verified.',
            },
            postmortem: JSON.parse(sampleIncidents.incidents[0].root_cause_draft).draft.postmortem,
          },
          reviewed_by: '100101',
          reviewed_at: '2026-12-03T11:00:00.000Z',
        };
        return jsonResponse(200, { incident: updated });
      }
      if (url.includes('/api/v1/incidents')) return jsonResponse(200, sampleIncidents);
      return jsonResponse(404, {});
    });

    renderTeamPage();

    const summaryInput = (await screen.findByLabelText('Summary')) as HTMLTextAreaElement;
    await userEvent.clear(summaryInput);
    await userEvent.type(summaryInput, 'Team reviewed: bank-network timeout verified.');

    const saveBtn = screen.getByRole('button', { name: 'Save changes' });
    expect(saveBtn).toBeEnabled();
    await userEvent.click(saveBtn);

    expect((await screen.findAllByText(/Team reviewed: bank-network timeout verified\./)).length).toBeGreaterThan(0);
    expect(screen.getByText(/Last edited by 100101/)).toBeInTheDocument();
  });
});
