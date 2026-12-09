# Event Store Design: Telemetry Storage, Retention, and Measured Sizing

## 1. Overview & Implemented Architecture
Perimeter is designed for self-hosted local, Kubernetes, and AWS execution. **Raw telemetry events (logs and trace spans) are ingested inside the cluster via OTLP/HTTP JSON (`POST /v1/traces`, `POST /v1/logs`) and stored behind the `EventStore` interface.**

Relational data (incidents, team directory, paging audit logs, and IAM authentication) lives in **PostgreSQL** (`deploy/db/init.sql` and `deploy/db/migrations/`). Raw telemetry events are handled by `services/correlation_engine/src/store/` with three backends selected via `PERIMETER_EVENT_STORE` in `src/store/provider.py`:
- **`memory` (`InMemoryEventStore`)**: Default for unit tests and lightweight local runs.
- **`mongo` (`MongoEventStore`)**: Local Docker Compose / cluster MongoDB (`perimeter_events.events`), bound to `127.0.0.1:27017` in dev.
- **`dynamodb` (`DynamoEventStore`)**: AWS DynamoDB table (`PERIMETER_DYNAMO_TABLE`, default `perimeter-events`) provisioned by Terraform (`deploy/terraform/data.tf`).

When `/correlate` or `/draft` runs without inline telemetry, `load_telemetry()` queries `EventStore.fetch_window(window_minutes=15)` across all services, derives per-service `p95_latency_seconds` and `error_rate_percent` metrics against the previous 15-minute window as baseline, and passes the bounded telemetry to the signal compressor.

---

## 2. Document Schema: `EventRecord` / `events` Collection

Each `EventRecord` (`src/store/base.py`) represents an ingested span, log, or metric:

```json
{
  "service": "checkout-service",
  "ts": "2026-12-03T11:15:00.000000Z",
  "event_type": "span",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "span_id": "00f067aa0ba902b7",
  "parent_span_id": "5fb397be34d23b0f",
  "status_code": 500,
  "duration_ms": 4200.0,
  "severity": "ERROR",
  "payload": {
    "name": "HTTP POST /checkout",
    "status_message": "Upstream timeout calling payment-gateway"
  },
  "incident_ids": ["c3d9a1f0-2810-4e52-b892-749e7bdfa112"]
}
```

---

## 3. Indexes, Retention, and Bounded Query Limits

### MongoDB Indexes (`deploy/mongo/init.js`)
- `idx_service_ts`: `{ service: 1, ts: -1 }` — per-service blast-radius queries (`fetch_events`, `tag_incident`).
- `idx_ts_service`: `{ ts: -1, service: 1 }` — cross-service trailing window queries (`fetch_window`).
- `idx_ttl_retention`: `{ ts: 1 }` with `expireAfterSeconds: 172800` (~48-hour retention). Because MongoDB TTL sweeps run periodically (~every 60s), all read queries explicitly filter `ts` between `start` and `end`.
- `idx_trace_id`: `{ trace_id: 1 }` (`sparse: true`) — distributed trace lookup.
- `idx_incident_events`: `{ incident_ids: 1, ts: -1 }` — incident audit trail (`fetch_by_incident`).

### DynamoDB Table Shape (`deploy/terraform/data.tf` & `src/store/dynamo.py`)
- **Partition key**: `service` (`S`), **Sort key**: `sk` (`S`, formatted `<UTC ISO8601>#<id>`).
- **TTL attribute**: `expires_at` (`N`, Unix epoch seconds set to `ts + 48 hours`).
- **Known scaling limit**: `fetch_window` uses a DynamoDB `Scan` with a filter on `ts` (applied *after* reading items), so `/correlate` and `/draft` read the table twice per call (current + previous window). This is acceptable for short demo runs; high-volume production would add a time-bucket GSI in Terraform.

### Bounded Query Limits (`bound_events` in `src/store/base.py`)
To prevent one noisy service from flooding a draft or starving other services:
- **Per-service cap**: `DEFAULT_MAX_EVENTS_PER_SERVICE = 500` (keeps the 500 newest events per service).
- **Total query cap**: `DEFAULT_MAX_EVENTS_PER_QUERY = 2,000` (applied after per-service capping in `bound_events`; MongoDB queries cap each service at `max_per_service` first, and DynamoDB `fetch_events` queries newest-first with `ScanIndexForward=False` capped at `max_per_service` per service).

---

## 4. Linking Events to Incidents
When `POST /draft` runs against live telemetry (`telemetry_source == "live"` in `src/api.py`), it calls:
```python
get_store().tag_incident(request.incident_id, report.impacted_services)
```
This tags all stored events for the impacted services in the 15-minute window with `incident_id` (using `$addToSet` in MongoDB, idempotent append in memory/DynamoDB), making them queryable via `fetch_by_incident(incident_id)`.

---

## 5. Measured Sizing and Latency (`src/store/benchmark.py`)

Measured via `python -m src.store.benchmark --count 1000` across the 6 demo services (`frontend-proxy`, `checkout-service`, `payment-gateway`, `bank-network`, `inventory-service`, `recommendation-engine`):

| Metric | Measured Value | Notes |
| :--- | :--- | :--- |
| **BSON document size (min / avg / max)** | **276 B / 294.8 B / 316 B** | Measured via `bson.BSON.encode` on 1,000 mixed spans/logs |
| **15-min working set (9,000 events)** | **~2.65 MB** | Derived from 294.8 B/doc × 9,000 |
| **48-hour uncompressed volume (1.7M events)** | **~501 MB** | Derived from 294.8 B/doc × 1,700,000 |
| **`InMemoryEventStore.insert_batch` (1,000 events)** | **0.01 ms** | Measured locally (Python 3.13) |
| **`InMemoryEventStore.fetch_window` (1,000 events)** | **0.70 ms** | Measured locally (Python 3.13) |
| **`load_telemetry` (1,000 events + metrics)** | **2.31 ms** | Measured locally (Python 3.13) |

*Note: Live `MongoEventStore` container timings were not run on this workstation because Docker Desktop was stopped; run `python -m src.store.benchmark --mongo-uri mongodb://127.0.0.1:27017 --count 1000` against a running Compose stack to record live MongoDB `collStats` and query latency.*
