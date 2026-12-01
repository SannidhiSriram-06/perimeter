"""Cached event store selection and telemetry loading for the correlation engine."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import math
import os
from typing import Any, NamedTuple

from .base import EventRecord, EventStore
from .dynamo import DynamoEventStore
from .in_memory import InMemoryEventStore
from .mongo import MongoEventStore

_cached_store: EventStore | None = None


class Telemetry(NamedTuple):
    """Plain-dict telemetry lists matching Span, LogLine, and MetricSample shapes."""

    spans: list[dict[str, Any]]
    logs: list[dict[str, Any]]
    metrics: list[dict[str, Any]]


def reset_store_cache() -> None:
    """Clear the cached EventStore instance (intended for tests)."""
    global _cached_store
    _cached_store = None


def get_store() -> EventStore:
    """Return the cached EventStore selected by PERIMETER_EVENT_STORE."""
    global _cached_store
    if _cached_store is not None:
        return _cached_store

    backend = os.getenv("PERIMETER_EVENT_STORE", "memory").strip().lower()
    if backend == "memory":
        _cached_store = InMemoryEventStore()
    elif backend == "mongo":
        mongo_uri = os.getenv("MONGO_URI")
        _cached_store = MongoEventStore(uri=mongo_uri) if mongo_uri else MongoEventStore()
    elif backend == "dynamodb":
        table_name = os.getenv("PERIMETER_DYNAMO_TABLE", "perimeter-events")
        _cached_store = DynamoEventStore(table_name=table_name)
    else:
        raise ValueError(
            f"Unsupported PERIMETER_EVENT_STORE={backend!r}; expected 'memory', 'mongo', or 'dynamodb'"
        )
    return _cached_store


def _utc_now_or(end_time: datetime | None) -> datetime:
    moment = end_time if end_time is not None else datetime.now(timezone.utc)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _format_iso_utc(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(0.95 * len(ordered)) - 1))
    return ordered[index]


def _is_error_span(record: EventRecord) -> bool:
    if record.status_code is not None and record.status_code >= 500:
        return True
    return record.severity is not None and record.severity.upper() == "ERROR"


def _compute_service_stats(
    spans: list[EventRecord],
) -> tuple[float | None, float | None]:
    if not spans:
        return None, None
    durations_sec = [s.duration_ms / 1000.0 for s in spans if s.duration_ms is not None]
    p95_sec = _p95(durations_sec)
    error_count = sum(1 for s in spans if _is_error_span(s))
    error_rate_pct = (error_count / len(spans)) * 100.0
    return p95_sec, error_rate_pct


def load_telemetry(
    store: EventStore,
    window_minutes: int = 15,
    end_time: datetime | None = None,
) -> Telemetry:
    """Load spans, logs, and derived per-service metrics for a trailing window."""
    t_end = _utc_now_or(end_time)
    current_events = store.fetch_window(window_minutes=window_minutes, end_time=t_end)
    if not current_events:
        return Telemetry(spans=[], logs=[], metrics=[])

    prev_end = t_end - timedelta(minutes=window_minutes, microseconds=1)
    previous_events = store.fetch_window(window_minutes=window_minutes, end_time=prev_end)

    spans: list[dict[str, Any]] = []
    logs: list[dict[str, Any]] = []
    metrics: list[dict[str, Any]] = []
    current_spans_by_service: dict[str, list[EventRecord]] = defaultdict(list)
    prev_spans_by_service: dict[str, list[EventRecord]] = defaultdict(list)

    for record in previous_events:
        if record.event_type == "span":
            prev_spans_by_service[record.service].append(record)

    for idx, record in enumerate(current_events, start=1):
        if record.event_type == "span":
            current_spans_by_service[record.service].append(record)
            spans.append(
                {
                    "span_id": record.span_id or f"span-{idx}",
                    "parent_span_id": record.parent_span_id,
                    "service_name": record.service,
                    "duration_ms": record.duration_ms,
                    "status_code": record.status_code,
                    "status_message": record.payload.get("status_message"),
                }
            )
        elif record.event_type == "log":
            logs.append(
                {
                    "id": str(record.payload.get("id") or f"log-{idx}"),
                    "service": record.service,
                    "level": (record.severity or "info").lower(),
                    "timestamp": _format_iso_utc(record.ts),
                    "message": str(record.payload.get("message") or ""),
                }
            )
        elif record.event_type == "metric":
            metrics.append(
                {
                    "id": str(record.payload.get("id") or f"met-{idx}"),
                    "service": record.service,
                    "name": record.payload.get("name"),
                    "value": record.payload.get("value"),
                    "baseline": record.payload.get("baseline"),
                    "timestamp": _format_iso_utc(record.ts),
                }
            )

    end_iso = _format_iso_utc(t_end)
    for service in sorted(current_spans_by_service):
        cur_p95, cur_err = _compute_service_stats(current_spans_by_service[service])
        prev_p95, prev_err = _compute_service_stats(prev_spans_by_service[service])
        if cur_p95 is not None:
            metrics.append(
                {
                    "id": f"met-{service}-p95-latency",
                    "service": service,
                    "name": "p95_latency_seconds",
                    "value": round(cur_p95, 4),
                    "baseline": round(prev_p95, 4) if prev_p95 is not None else None,
                    "timestamp": end_iso,
                }
            )
        if cur_err is not None:
            metrics.append(
                {
                    "id": f"met-{service}-error-rate",
                    "service": service,
                    "name": "error_rate_percent",
                    "value": round(cur_err, 2),
                    "baseline": round(prev_err, 2) if prev_err is not None else None,
                    "timestamp": end_iso,
                }
            )

    return Telemetry(spans=spans, logs=logs, metrics=metrics)
