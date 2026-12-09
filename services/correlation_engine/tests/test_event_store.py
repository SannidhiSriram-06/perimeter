from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from src.store import (
    EventRecord,
    InMemoryEventStore,
    MongoEventStore,
    fetch_events,
    fetch_window,
    load_events,
)


def test_load_and_fetch_events_in_memory() -> None:
    now = datetime.now(timezone.utc)
    store = InMemoryEventStore()
    inserted = load_events(
        store,
        [
            {
                "service": "checkout-service",
                "ts": now - timedelta(minutes=5),
                "event_type": "span",
                "status_code": 500,
                "incident_ids": ["incident-1"],
            },
            EventRecord(
                service="payment-gateway",
                ts=now - timedelta(minutes=10),
                event_type="log",
                severity="ERROR",
            ),
            {
                "service": "inventory-service",
                "ts": now - timedelta(minutes=25),
                "event_type": "span",
            },
        ],
    )

    result = fetch_events(
        store,
        ["checkout-service", "payment-gateway", "inventory-service"],
        end_time=now,
    )

    assert inserted == 3
    assert [event.service for event in result] == [
        "checkout-service",
        "payment-gateway",
    ]
    assert store.fetch_by_incident("incident-1")[0].service == "checkout-service"


def test_fetch_events_includes_window_boundaries_and_sorts_by_service_then_time() -> None:
    now = datetime.now(timezone.utc)
    store = InMemoryEventStore()
    store.insert_batch(
        [
            EventRecord(
                service="b",
                ts=now,
                event_type="span",
            ),
            EventRecord(
                service="a",
                ts=now - timedelta(minutes=15),
                event_type="log",
            ),
            EventRecord(
                service="a",
                ts=now - timedelta(minutes=1),
                event_type="span",
            ),
            EventRecord(
                service="a",
                ts=now + timedelta(seconds=1),
                event_type="span",
            ),
        ]
    )

    result = store.fetch_events(["b", "a"], end_time=now)

    assert [(event.service, event.ts) for event in result] == [
        ("a", now - timedelta(minutes=1)),
        ("a", now - timedelta(minutes=15)),
        ("b", now),
    ]


def test_load_events_validates_records_and_empty_batch() -> None:
    store = InMemoryEventStore()

    assert load_events(store, []) == 0
    with pytest.raises(ValueError):
        load_events(store, [{"service": "", "event_type": "span"}])


def test_fetch_events_rejects_non_positive_window() -> None:
    store = InMemoryEventStore()

    with pytest.raises(ValueError, match="window_minutes"):
        fetch_events(store, ["checkout-service"], window_minutes=0)


def test_naive_timestamps_are_normalized_to_utc() -> None:
    event = EventRecord(
        service="checkout-service",
        ts=datetime(2026, 11, 23, 12, 0),
        event_type="span",
    )

    assert event.ts.tzinfo == timezone.utc


def test_fetch_window_returns_all_services_in_trailing_window() -> None:
    now = datetime.now(timezone.utc)
    store = InMemoryEventStore()
    store.insert_batch(
        [
            EventRecord(service="svc-b", ts=now - timedelta(minutes=2), event_type="span"),
            EventRecord(service="svc-a", ts=now - timedelta(minutes=15), event_type="log"),
            EventRecord(service="svc-a", ts=now - timedelta(minutes=1), event_type="span"),
            EventRecord(service="svc-c", ts=now - timedelta(minutes=20), event_type="span"),
            EventRecord(service="svc-d", ts=now + timedelta(seconds=1), event_type="span"),
        ]
    )

    result = fetch_window(store, window_minutes=15, end_time=now)

    assert [(event.service, event.ts) for event in result] == [
        ("svc-a", now - timedelta(minutes=1)),
        ("svc-a", now - timedelta(minutes=15)),
        ("svc-b", now - timedelta(minutes=2)),
    ]


class _FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs
        self.last_sort: Any = None
        self.last_limit: int | None = None

    def sort(self, key_or_list: Any, direction: Any = None) -> "_FakeCursor":
        self.last_sort = key_or_list if direction is None else (key_or_list, direction)
        sort_spec = key_or_list if isinstance(key_or_list, list) else [(key_or_list, direction or 1)]
        for field, order in reversed(sort_spec):
            self._docs.sort(key=lambda d: d[field], reverse=(order == -1))
        return self

    def limit(self, value: int) -> "_FakeCursor":
        self.last_limit = value
        return self

    def __iter__(self):
        docs = self._docs[: self.last_limit] if self.last_limit is not None else self._docs
        return iter(docs)


class _FakeCollection:
    def __init__(self) -> None:
        self.queries: list[dict[str, Any]] = []
        self.distinct_queries: list[tuple[str, dict[str, Any]]] = []
        self.docs: list[dict[str, Any]] = []
        self.last_cursor: _FakeCursor | None = None
        self.cursors: list[_FakeCursor] = []

    @staticmethod
    def _matches(doc: dict[str, Any], query: dict[str, Any]) -> bool:
        if "service" in query:
            svc_filter = query["service"]
            if isinstance(svc_filter, dict) and "$in" in svc_filter:
                if doc["service"] not in svc_filter["$in"]:
                    return False
            elif doc["service"] != svc_filter:
                return False
        if "ts" in query:
            ts_filter = query["ts"]
            if "$gte" in ts_filter and doc["ts"] < ts_filter["$gte"]:
                return False
            if "$lte" in ts_filter and doc["ts"] > ts_filter["$lte"]:
                return False
        return True

    def distinct(self, field: str, query: dict[str, Any]) -> list[Any]:
        self.distinct_queries.append((field, query))
        seen: list[Any] = []
        for doc in self.docs:
            if self._matches(doc, query) and doc[field] not in seen:
                seen.append(doc[field])
        return seen

    def find(self, query: dict[str, Any]) -> _FakeCursor:
        self.queries.append(query)
        matched = [doc for doc in self.docs if self._matches(doc, query)]
        cursor = _FakeCursor(matched)
        self.last_cursor = cursor
        self.cursors.append(cursor)
        return cursor


def test_mongo_store_fetch_window_queries_time_range_without_service_filter() -> None:
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    store = MongoEventStore.__new__(MongoEventStore)
    fake_collection = _FakeCollection()
    fake_collection.docs = [
        {"_id": "abc", "service": "checkout-service", "ts": now - timedelta(minutes=3), "event_type": "span"},
        {"_id": "def", "service": "payment-gateway", "ts": now - timedelta(minutes=5), "event_type": "log"},
    ]
    store.collection = fake_collection  # type: ignore[assignment]

    events = store.fetch_window(window_minutes=15, end_time=now)

    assert len(events) == 2
    assert [e.service for e in events] == ["checkout-service", "payment-gateway"]
    assert fake_collection.distinct_queries == [
        ("service", {"ts": {"$gte": now - timedelta(minutes=15), "$lte": now}})
    ]
    assert fake_collection.queries == [
        {"service": "checkout-service", "ts": {"$gte": now - timedelta(minutes=15), "$lte": now}},
        {"service": "payment-gateway", "ts": {"$gte": now - timedelta(minutes=15), "$lte": now}},
    ]
    assert fake_collection.last_cursor is not None
    assert fake_collection.last_cursor.last_sort == [("ts", -1)]
    assert fake_collection.last_cursor.last_limit == 500

    with pytest.raises(ValueError, match="window_minutes"):
        store.fetch_window(window_minutes=0)


def test_mongo_store_caps_noisy_service_per_service_before_global_limit() -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    store = MongoEventStore.__new__(MongoEventStore)
    fake_collection = _FakeCollection()

    # 3,000 newest events from noisy service + 5 + 5 older events from quiet services
    noisy_docs = [
        {
            "_id": f"n-{i}",
            "service": "aaa-noisy",
            "ts": now - timedelta(milliseconds=i),
            "event_type": "log",
            "payload": {"message": f"noise-{i}"},
        }
        for i in range(3_000)
    ]
    quiet_docs_1 = [
        {
            "_id": f"q1-{i}",
            "service": "zzz-quiet-1",
            "ts": now - timedelta(minutes=5, seconds=i),
            "event_type": "span",
            "span_id": f"q1-{i}",
        }
        for i in range(5)
    ]
    quiet_docs_2 = [
        {
            "_id": f"q2-{i}",
            "service": "zzz-quiet-2",
            "ts": now - timedelta(minutes=6, seconds=i),
            "event_type": "span",
            "span_id": f"q2-{i}",
        }
        for i in range(5)
    ]
    fake_collection.docs = noisy_docs + quiet_docs_1 + quiet_docs_2
    store.collection = fake_collection  # type: ignore[assignment]

    window_events = store.fetch_window(window_minutes=15, end_time=now)
    fetched_events = store.fetch_events(
        ["aaa-noisy", "zzz-quiet-1", "zzz-quiet-2"], window_minutes=15, end_time=now
    )

    for result in (window_events, fetched_events):
        by_svc: dict[str, list[EventRecord]] = {}
        for ev in result:
            by_svc.setdefault(ev.service, []).append(ev)
        assert len(result) == 510
        assert len(by_svc["aaa-noisy"]) == 500
        assert len(by_svc["zzz-quiet-1"]) == 5
        assert len(by_svc["zzz-quiet-2"]) == 5
        assert by_svc["aaa-noisy"][0].ts == now
        assert by_svc["aaa-noisy"][-1].ts == now - timedelta(milliseconds=499)


def test_get_store_caches_instance_and_respects_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.store.provider import get_store, reset_store_cache

    reset_store_cache()
    monkeypatch.delenv("PERIMETER_EVENT_STORE", raising=False)

    s1 = get_store()
    s2 = get_store()
    assert isinstance(s1, InMemoryEventStore)
    assert s1 is s2

    reset_store_cache()
    monkeypatch.setenv("PERIMETER_EVENT_STORE", "mongo")
    monkeypatch.setenv("MONGO_URI", "mongodb://127.0.0.1:27017")
    s_mongo = get_store()
    assert isinstance(s_mongo, MongoEventStore)

    reset_store_cache()
    monkeypatch.setenv("PERIMETER_EVENT_STORE", "unknown-backend")
    with pytest.raises(ValueError, match="PERIMETER_EVENT_STORE"):
        get_store()
    reset_store_cache()


def test_load_telemetry_empty_store_returns_empty_namedtuple() -> None:
    from src.store.provider import Telemetry, load_telemetry

    store = InMemoryEventStore()
    telemetry = load_telemetry(store)

    assert isinstance(telemetry, Telemetry)
    assert telemetry.spans == []
    assert telemetry.logs == []
    assert telemetry.metrics == []


def test_load_telemetry_derives_spans_logs_and_metrics_with_baseline() -> None:
    from src.store.provider import load_telemetry

    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    store = InMemoryEventStore()

    # Previous window (20 minutes ago): healthy baseline for checkout-service & payment-gateway
    store.insert_batch(
        [
            EventRecord(
                service="checkout-service",
                ts=now - timedelta(minutes=20),
                event_type="span",
                span_id="prev-co-1",
                duration_ms=200.0,
                status_code=200,
            ),
            EventRecord(
                service="payment-gateway",
                ts=now - timedelta(minutes=22),
                event_type="span",
                span_id="prev-pg-1",
                duration_ms=150.0,
                status_code=200,
            ),
        ]
    )

    # Current window (last 15 minutes): two-service failure cascade + error log
    store.insert_batch(
        [
            EventRecord(
                service="checkout-service",
                ts=now - timedelta(minutes=2),
                event_type="span",
                span_id="cur-co-1",
                parent_span_id=None,
                duration_ms=4200.0,
                status_code=500,
                severity="ERROR",
                payload={"status_message": "payment failed"},
            ),
            EventRecord(
                service="payment-gateway",
                ts=now - timedelta(minutes=2),
                event_type="span",
                span_id="cur-pg-1",
                parent_span_id="cur-co-1",
                duration_ms=4000.0,
                status_code=504,
                severity="ERROR",
                payload={"status_message": "bank timeout"},
            ),
            EventRecord(
                service="payment-gateway",
                ts=now - timedelta(minutes=1),
                event_type="log",
                severity="ERROR",
                payload={"message": "socket timeout"},
            ),
        ]
    )

    telemetry = load_telemetry(store, window_minutes=15, end_time=now)

    assert len(telemetry.spans) == 2
    span_by_id = {s["span_id"]: s for s in telemetry.spans}
    assert span_by_id["cur-co-1"]["service_name"] == "checkout-service"
    assert span_by_id["cur-pg-1"]["parent_span_id"] == "cur-co-1"
    assert span_by_id["cur-pg-1"]["status_code"] == 504
    assert span_by_id["cur-pg-1"]["status_message"] == "bank timeout"

    assert len(telemetry.logs) == 1
    assert telemetry.logs[0]["service"] == "payment-gateway"
    assert telemetry.logs[0]["level"] == "error"
    assert telemetry.logs[0]["message"] == "socket timeout"

    metrics_by_key = {(m["service"], m["name"]): m for m in telemetry.metrics}
    co_lat = metrics_by_key[("checkout-service", "p95_latency_seconds")]
    assert co_lat["value"] == pytest.approx(4.2)
    assert co_lat["baseline"] == pytest.approx(0.2)

    pg_err = metrics_by_key[("payment-gateway", "error_rate_percent")]
    assert pg_err["value"] == pytest.approx(100.0)
    assert pg_err["baseline"] == pytest.approx(0.0)


def test_tag_incident_links_events_without_duplicates() -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    store = InMemoryEventStore()
    store.insert_batch(
        [
            EventRecord(service="checkout-service", ts=now - timedelta(minutes=2), event_type="span", span_id="s1"),
            EventRecord(service="payment-gateway", ts=now - timedelta(minutes=3), event_type="log"),
            EventRecord(service="unrelated-svc", ts=now - timedelta(minutes=2), event_type="span", span_id="s2"),
            EventRecord(service="checkout-service", ts=now - timedelta(minutes=25), event_type="span", span_id="old"),
        ]
    )

    tagged = store.tag_incident("inc-42", ["checkout-service", "payment-gateway"], window_minutes=15, end_time=now)
    assert tagged == 2

    # Re-tagging the same incident is idempotent
    tagged_again = store.tag_incident("inc-42", ["checkout-service", "payment-gateway"], window_minutes=15, end_time=now)
    assert tagged_again == 0

    linked = store.fetch_by_incident("inc-42")
    assert len(linked) == 2
    assert {e.service for e in linked} == {"checkout-service", "payment-gateway"}
    assert all(e.incident_ids == ["inc-42"] for e in linked)


def test_fetch_window_bounds_noisy_service_so_other_services_survive() -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    store = InMemoryEventStore()

    # Noisy service 'aaa-noisy' emits 20 events, 'zzz-quiet' emits 3 events
    noisy = [
        EventRecord(
            service="aaa-noisy",
            ts=now - timedelta(seconds=i),
            event_type="log",
            payload={"message": f"noise-{i}"},
        )
        for i in range(20)
    ]
    quiet = [
        EventRecord(
            service="zzz-quiet",
            ts=now - timedelta(seconds=i),
            event_type="span",
            span_id=f"q-{i}",
        )
        for i in range(3)
    ]
    store.insert_batch(noisy + quiet)

    bounded = store.fetch_window(window_minutes=15, end_time=now, max_per_service=5, limit=10)

    by_svc: dict[str, list[EventRecord]] = {}
    for ev in bounded:
        by_svc.setdefault(ev.service, []).append(ev)

    assert len(bounded) == 8
    assert len(by_svc["aaa-noisy"]) == 5
    assert len(by_svc["zzz-quiet"]) == 3
    # Kept the 5 newest from aaa-noisy
    assert by_svc["aaa-noisy"][0].ts == now
    assert by_svc["aaa-noisy"][-1].ts == now - timedelta(seconds=4)


def test_benchmark_measures_bson_sizes_and_in_memory_timings() -> None:
    from src.store.benchmark import benchmark_store, generate_sample_events, measure_bson_sizes

    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    events = generate_sample_events(count=30, end_time=now)
    sizes = measure_bson_sizes(events)
    assert sizes["count"] == 30
    assert sizes["min_bytes"] > 0
    assert sizes["avg_bytes"] >= sizes["min_bytes"]
    assert sizes["max_bytes"] >= sizes["avg_bytes"]

    result = benchmark_store(InMemoryEventStore(), events, now)
    assert result["inserted"] == 30
    assert result["fetched"] == 30
    assert result["insert_ms"] >= 0.0
    assert result["fetch_window_ms"] >= 0.0
    assert result["load_telemetry_ms"] >= 0.0
