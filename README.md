# Perimeter

[![CI](https://github.com/SannidhiSriram-06/perimeter/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/SannidhiSriram-06/perimeter/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Self-hosted incident correlation and on-call routing for Kubernetes. Perimeter traces the real dependency chain behind an alert, drafts a root-cause report for a human to review, and pages on-call responders on Telegram. It runs inside your cluster, and raw telemetry stays there. What goes out: Telegram messages (alert name, services, a dashboard link) and, unless you point Perimeter at a self-hosted model, a compressed incident summary sent to Groq for drafting.

> Watching every edge of your infrastructure, from inside it.

## Why

- **Faster triage.** Engineers often spend 20–40 minutes digging through logs, metrics and traces for an incident. Perimeter walks OpenTelemetry trace edges from the alerting service, so only causally linked services are considered.
- **Auditable.** Blast-radius scoping is a deterministic graph traversal. Every "why we looked at this service" decision can be traced.
- **Data sovereignty.** No per-seat SaaS tier. Bring your own Groq key, or use a self-hosted OpenAI-compatible model (`PERIMETER_LLM_BASE_URL`).

## How it works

```mermaid
flowchart LR
    Svc[Services] -->|OTLP traces and logs| OTel[OTel Collector]
    OTel --> Store[Event store]
    Prom[Prometheus alert] --> BFF[Alert webhook<br/>BFF]
    BFF --> Graph[Blast-radius BFS]
    Store --> Graph
    Graph --> Comp[Signal compressor]
    Store --> Comp
    Comp --> LLM[LLM draft]
    LLM --> Check[Fact checker]
    Check --> Dash[Dashboard review]
    BFF --> Router[On-call router]
    Router --> Tele[Telegram]

    classDef built fill:#dcfce7,stroke:#16a34a,color:#14532d
    class Svc,OTel,Store,BFF,Graph,Comp,LLM,Check,Dash,Router,Tele built
```

All of these are in the repository. The event store is in memory by default, with MongoDB and
DynamoDB backends (see [docs/design/Event_Store_Design.md](docs/design/Event_Store_Design.md)).

On AWS the same pieces run on EKS: RDS PostgreSQL for incidents and users, DynamoDB for events, images from ECR,
deployment by ArgoCD and secrets from Vault through External Secrets.

## Status

Last updated 2026-12-03. The engine now works from **live telemetry** when the store has spans, and says so in
`telemetry_source` (`live`, `request` or `mock`). It uses mock sample data only when `PERIMETER_ALLOW_MOCK` is `true`
(off by default), and marks those incidents as mock. **No accuracy numbers have been measured yet**: benchmark results so far are mock against mock.

| Component | Status |
| :--- | :--- |
| Service dependency graph and BFS blast radius (upstream, downstream, both) | Built, tested |
| OTLP/HTTP JSON ingest and event store (memory, MongoDB, DynamoDB) | Built, tested. Memory store never evicts; DynamoDB reads scan the table; not run against AWS |
| Live telemetry end to end (test services, collector, engine) | Verified on Minikube |
| Alert webhook (BFF): secret-protected, de-duplicates by fingerprint, handles resolved alerts, retries failed steps when Alertmanager repeats an alert | Built, tested |
| Correlation engine HTTP API | Built, tested. Optional bearer token (`PERIMETER_ENGINE_TOKEN`); still keep it inside the cluster |
| Signal compressor, LLM root-cause draft and fact-checking validator | Built, tested with Groq (`openai/gpt-oss-120b`). A self-hosted OpenAI-compatible model is supported, tested against a stand-in server only. The checker verifies cited facts, **not** that the root cause or next steps are right |
| On-call router: scoring by availability, seniority and service skills | Built, tested. Called for every new incident |
| Telegram paging with a record of each page | Built, tested against a stand-in Telegram server; **not yet sent through the real API**. Needs a bot token and real chat IDs. No acknowledgement or escalation timer |
| IAM login, role-scoped team directory, incidents and services APIs | Built, tested against Postgres |
| React dashboard | Built, tested. Admins review and finalize; team members read. No report export |
| PostgreSQL schema, migrations and RDS setup script | Built; migrations tested on new and existing databases |
| Six instrumented test services (traces, logs, `/metrics`) and load generator | Built |
| Prometheus alert rules for the test services | Written; not yet confirmed to fire in a chaos run |
| Chaos scenarios, benchmark and LLM scorers, harness, end-to-end timer | Built; no live results yet |
| CI: tests with coverage gate, lint, security scans, image builds | Built |
| Terraform for AWS | Written and validated; not applied |
| Image publishing to ECR, ArgoCD, AWS Helm values | Written, checked locally; not run against AWS |
| Vault and External Secrets | Tested on Minikube; not run on EKS |

## Quick start

Requirements: Python 3.11+, Node.js 20+, Docker with Compose.

Run the correlation engine tests (includes the chaos harness tests):

```bash
cd services/correlation_engine
pip install -r requirements-dev.txt
python3 -m pytest tests/
```

Run the backend tests (they need PostgreSQL loaded from `deploy/db/init.sql`; see [deploy/README.md](deploy/README.md)) and the dashboard tests:

```bash
cd services/bff-server && npm ci && TEST_DATABASE_URL=postgres://perimeter:<password>@localhost:5432/perimeter_db npm test
cd services/dashboard && npm ci && npm test
```

Score the chaos scenarios offline: `python evaluation/run_chaos.py --scenario all --dry-run`.

Test the on-call Telegram dispatcher: `python scripts/telegram_hello.py` (see [docs/telegram-bot.md](docs/telegram-bot.md) for BotFather setup).

Run the demo. It starts Postgres, the correlation engine and the BFF in Docker, applies the database migrations, sends an alert to the webhook, and prints the stored incident with its blast radius. There is no cluster, so it uses mock sample data. It reuses an existing `.env` and database volume, so on a machine with real dev data it adds a row there. With `GROQ_API_KEY` set, a draft is added to the incident a few seconds later:

```bash
./scripts/demo.sh
```

Print the mock telemetry summary without Docker: `cd services/correlation_engine && python -m src.mock`.

Start the stack yourself (the demo does this and also fills `.env` with random secrets):

```bash
cp .env.example .env   # then replace the change_me values
docker compose --env-file .env -f deploy/docker-compose.yml up -d --build
```

Demo logins use the seeded users (`10001` admin, `100101` team member) with the dev-only password `perimeter-dev`. See [deploy/README.md](deploy/README.md) for the database details.

### Run everything locally and open the dashboard

```bash
./scripts/demo.sh                      # Postgres, engine and BFF in Docker, plus one test alert
cd services/dashboard && npm ci && npm run dev    # dashboard at http://localhost:5173
```

| What | URL |
| :--- | :--- |
| Dashboard | http://localhost:5173 (use `localhost`, not `127.0.0.1`, because of CORS) |
| BFF API | http://localhost:3001 |
| Correlation engine | http://localhost:8000 (`/docs` for the interactive API) |

Log in with ID `10001` (admin) or `100101` (team member), password `perimeter-dev`. Admin pages: `/admin` (home), `/admin/directory`, `/admin/evaluation`, `/admin/incidents/<incident id>/review`. Team members land on `/team`. The incident id is printed by the webhook call in `demo.sh`. Stop everything with `docker compose --env-file .env -f deploy/docker-compose.yml down`.

Build the alert webhook service:

```bash
cd services/bff-server
npm ci
npm run build
```

## Repository layout

```
services/
  correlation_engine/   Python (FastAPI): ingest (src/ingest), event store (src/store), graph + BFS (src/graph), compressor (src/compressor), LLM draft + validator (src/llm), on-call router (src/router), mock telemetry (src/mock), HTTP API (src/api.py), tests, Dockerfile
  bff-server/           Node.js: alert webhook (src/alerts), IAM login (src/auth), Team Directory (src/teams), incidents (src/incidents), services (src/services), evaluation (src/evaluation), tests, Dockerfile
  dashboard/            React + Vite + TypeScript: login, role guards, admin (directory, evaluation, draft review) and team pages, tests
  test-services/        Six instrumented FastAPI services and a load generator for chaos runs
evaluation/
  chaos/                Chaos Mesh manifests (pod kill, network delay, stress)
  benchmark/            Ground truth, scorer, offline results
  run_chaos.py          Chaos execution harness (dry-run works offline; live mode needs a cluster)
deploy/
  docker-compose.yml    Local stack: PostgreSQL, correlation engine, BFF
  db/                   Schema, migrations, dev seed data and RDS setup script
  k8s/                  Minikube bootstrap (up.sh, Helm values, alert rules, test services)
  helm/perimeter/       Helm chart: BFF, engine, dev Postgres; dashboard and AWS values
  terraform/            AWS infrastructure: VPC, EKS, RDS, DynamoDB, ECR, IAM
  argocd/               GitOps application and publishing notes
  vault/                Vault, External Secrets and setup script
docs/
  llm-output-schema.md  Contract between the model, the validator and the dashboard
  router-scoring.md     On-call router scoring spec
  telegram-bot.md       Telegram bot configuration and dispatch guide
  design/               Event_Store_Design.md
  evaluation/           Chaos_Scenarios.md, Live_Chaos_Execution_Report.md
  wireframes/           Dashboard wireframes (SVG)
scripts/
  demo.sh               One-command demo
  telegram_hello.py     On-call Telegram bot hello dispatcher
.github/                CI workflows and CODEOWNERS
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the branch model, pull request rules and commit format.

## Security

See [SECURITY.md](SECURITY.md) for how to report vulnerabilities.

## License

MIT. See [LICENSE](LICENSE).

*Academic note:* Perimeter is an engineering capstone project. Its accuracy claims are measured in a controlled, self-injected fault environment, not in production.
