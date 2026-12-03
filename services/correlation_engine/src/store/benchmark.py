"""Benchmark insert latency, fetch latency, and BSON document sizes for Perimeter's event stores.

Run from services/correlation_engine:
    python -m src.store.benchmark
    python -m src.store.benchmark --mongo-uri mongodb://127.0.0.1:27017 --count 1000
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import statistics
import time
from typing import Any

from bson import BSON

from .base import EventRecord, EventStore
from .in_memory import InMemoryEventStore
from .provider import load_telemetry

DEMO_SERVICES = (
    "frontend-proxy",
    "checkout-service",
    "payment-gateway",
    "bank-network",
    "inventory-service",
    "recommendation-engine",
)


def generate_sample_events(count: int = 1000, end_time: datetime | None = None) -> list[EventRecord]:
    """Build `count` realistic span and log EventRecord items across the 6 demo services."""
    now = end_time or datetime.now(timezone.utc)
    records: list[EventRecord] = []
    for i in range(count):
        svc = DEMO_SERVICES[i % len(DEMO_SERVICES)]
        ts = now - timedelta(seconds=(i % 900))
        if i % 3 == 0:
            records.append(
                EventRecord(
                    service=svc,
                    ts=ts,
                    event_type="log",
                    trace_id=f"trace-{i // 6:06d}",
                    span_id=f"span-{i:06d}",
                    severity="ERROR" if svc in ("payment-gateway", "bank-network") else "INFO",
                    payload={"id": f"log-{i:06d}", "message": f"handled request {i} on {svc}"},
                )
            )
        else:
            is_err = svc in ("payment-gateway", "bank-network") and (i % 2 == 0)
            records.append(
                EventRecord(
                    service=svc,
                    ts=ts,
                    event_type="span",
                    trace_id=f"trace-{i // 6:06d}",
                    span_id=f"span-{i:06d}",
                    parent_span_id=f"span-{max(0, i - 1):06d}" if i % 6 != 0 else None,
                    status_code=500 if is_err else 200,
                    duration_ms=4200.0 if is_err else 35.0,
                    severity="ERROR" if is_err else None,
                    payload={"name": f"HTTP POST /{svc}", "status_message": "upstream timeout" if is_err else "OK"},
                )
            )
    return records


def measure_bson_sizes(events: list[EventRecord]) -> dict[str, float | int]:
    """Measure exact BSON-encoded byte sizes for a list of EventRecord items."""
    sizes = [len(BSON.encode(event.model_dump(mode="python"))) for event in events]
    return {
        "count": len(sizes),
        "min_bytes": min(sizes),
        "avg_bytes": round(statistics.mean(sizes), 1),
        "max_bytes": max(sizes),
    }


def benchmark_store(store: EventStore, events: list[EventRecord], end_time: datetime) -> dict[str, Any]:
    """Measure insert_batch, fetch_window, and load_telemetry wall-clock latency in milliseconds."""
    t0 = time.perf_counter()
    inserted = store.insert_batch(events)
    t1 = time.perf_counter()
    fetched = store.fetch_window(window_minutes=15, end_time=end_time)
    t2 = time.perf_counter()
    telemetry = load_telemetry(store, window_minutes=15, end_time=end_time)
    t3 = time.perf_counter()

    return {
        "inserted": inserted,
        "fetched": len(fetched),
        "spans": len(telemetry.spans),
        "logs": len(telemetry.logs),
        "metrics": len(telemetry.metrics),
        "insert_ms": round((t1 - t0) * 1000.0, 2),
        "fetch_window_ms": round((t2 - t1) * 1000.0, 2),
        "load_telemetry_ms": round((t3 - t2) * 1000.0, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Perimeter event stores.")
    parser.add_argument("--count", type=int, default=1000, help="Number of synthetic events to insert.")
    parser.add_argument("--mongo-uri", default="", help="Optional MongoDB URI to benchmark MongoEventStore.")
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    events = generate_sample_events(count=args.count, end_time=now)
    report: dict[str, Any] = {
        "bson_sizes": measure_bson_sizes(events),
        "in_memory": benchmark_store(InMemoryEventStore(), events, now),
    }

    if args.mongo_uri:
        from pymongo.errors import PyMongoError

        from .mongo import MongoEventStore

        mongo_store = MongoEventStore(uri=args.mongo_uri, db_name="perimeter_events_bench")
        try:
            mongo_store.collection.drop()
            report["mongo"] = benchmark_store(mongo_store, events, now)
            stats = mongo_store.db.command("collStats", "events")
            report["mongo"]["coll_avg_obj_size"] = stats.get("avgObjSize")
            report["mongo"]["total_index_size_bytes"] = stats.get("totalIndexSize")
        except PyMongoError as err:
            report["mongo_error"] = str(err)
        finally:
            mongo_store.close()

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
