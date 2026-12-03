from datetime import datetime
from typing import Sequence
from uuid import uuid4

from .base import (
    DEFAULT_MAX_EVENTS_PER_QUERY,
    DEFAULT_MAX_EVENTS_PER_SERVICE,
    EventRecord,
    EventStore,
    bound_events,
    time_window,
)


class InMemoryEventStore(EventStore):
    """In-memory event store for tests and local use without MongoDB."""

    def __init__(self) -> None:
        self.events: list[EventRecord] = []

    def insert_event(self, event: EventRecord) -> str:
        self.events.append(event)
        return str(uuid4())

    def insert_batch(self, events: Sequence[EventRecord]) -> int:
        self.events.extend(events)
        return len(events)

    def fetch_events(
        self,
        services: Sequence[str],
        window_minutes: int = 15,
        end_time: datetime | None = None,
        max_per_service: int = DEFAULT_MAX_EVENTS_PER_SERVICE,
        limit: int = DEFAULT_MAX_EVENTS_PER_QUERY,
    ) -> list[EventRecord]:
        start, end = time_window(window_minutes, end_time)
        requested = set(services)
        results = [
            event
            for event in self.events
            if event.service in requested and start <= event.ts <= end
        ]
        return bound_events(results, max_per_service=max_per_service, limit=limit)

    def fetch_window(
        self,
        window_minutes: int = 15,
        end_time: datetime | None = None,
        max_per_service: int = DEFAULT_MAX_EVENTS_PER_SERVICE,
        limit: int = DEFAULT_MAX_EVENTS_PER_QUERY,
    ) -> list[EventRecord]:
        start, end = time_window(window_minutes, end_time)
        results = [event for event in self.events if start <= event.ts <= end]
        return bound_events(results, max_per_service=max_per_service, limit=limit)

    def fetch_by_incident(self, incident_id: str) -> list[EventRecord]:
        results = [event for event in self.events if incident_id in event.incident_ids]
        return sorted(results, key=lambda event: -event.ts.timestamp())

    def tag_incident(
        self,
        incident_id: str,
        services: Sequence[str],
        window_minutes: int = 15,
        end_time: datetime | None = None,
    ) -> int:
        start, end = time_window(window_minutes, end_time)
        requested = set(services)
        if not requested:
            return 0
        tagged = 0
        for event in self.events:
            if event.service in requested and start <= event.ts <= end and incident_id not in event.incident_ids:
                event.incident_ids.append(incident_id)
                tagged += 1
        return tagged
