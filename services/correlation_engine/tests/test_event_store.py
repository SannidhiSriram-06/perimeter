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

    def sort(self, key_or_list: Any, direction: Any = None) -> "_FakeCursor":
        self.last_sort = key_or_list if direction is None else (key_or_list, direction)
        return self

    def __iter__(self):
        return iter(self._docs)


class _FakeCollection:
    def __init__(self) -> None:
        self.queries: list[dict[str, Any]] = []
        self.docs: list[dict[str, Any]] = []
        self.last_cursor: _FakeCursor | None = None

    def find(self, query: dict[str, Any]) -> _FakeCursor:
        self.queries.append(query)
        self.last_cursor = _FakeCursor(list(self.docs))
        return self.last_cursor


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
    assert fake_collection.queries == [
        {"ts": {"$gte": now - timedelta(minutes=15), "$lte": now}}
    ]
    assert fake_collection.last_cursor is not None
    assert fake_collection.last_cursor.last_sort == [("service", 1), ("ts", -1)]

    with pytest.raises(ValueError, match="window_minutes"):
        store.fetch_window(window_minutes=0)
