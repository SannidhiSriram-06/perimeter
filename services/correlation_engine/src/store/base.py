from abc import ABC, abstractmethod
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Literal, Sequence

from pydantic import BaseModel, ConfigDict, Field, field_validator

DEFAULT_MAX_EVENTS_PER_SERVICE = 500
DEFAULT_MAX_EVENTS_PER_QUERY = 2_000


class EventRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service: str = Field(min_length=1)
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    event_type: Literal["span", "log", "metric"]
    trace_id: str | None = None
    span_id: str | None = None
    parent_span_id: str | None = None
    status_code: int | None = None
    duration_ms: float | None = None
    severity: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    incident_ids: list[str] = Field(default_factory=list)

    @field_validator("ts")
    @classmethod
    def normalize_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def time_window(
    window_minutes: int,
    end_time: datetime | None = None,
) -> tuple[datetime, datetime]:
    if window_minutes <= 0:
        raise ValueError("window_minutes must be greater than zero")

    end = end_time or datetime.now(timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    else:
        end = end.astimezone(timezone.utc)
    return end - timedelta(minutes=window_minutes), end


class EventStore(ABC):
    """Storage interface for raw Perimeter telemetry events."""

    @abstractmethod
    def insert_event(self, event: EventRecord) -> str:
        """Insert one event and return its storage identifier."""

    @abstractmethod
    def insert_batch(self, events: Sequence[EventRecord]) -> int:
        """Insert events and return the number inserted."""

    @abstractmethod
    def fetch_events(
        self,
        services: Sequence[str],
        window_minutes: int = 15,
        end_time: datetime | None = None,
    ) -> list[EventRecord]:
        """Fetch events for services in the trailing time window."""

    @abstractmethod
    def fetch_window(
        self,
        window_minutes: int = 15,
        end_time: datetime | None = None,
    ) -> list[EventRecord]:
        """Fetch events across all services in the trailing time window."""

    @abstractmethod
    def fetch_by_incident(self, incident_id: str) -> list[EventRecord]:
        """Fetch events tagged with an incident identifier."""

    @abstractmethod
    def tag_incident(
        self,
        incident_id: str,
        services: Sequence[str],
        window_minutes: int = 15,
        end_time: datetime | None = None,
    ) -> int:
        """Tag events for impacted services in the window with an incident ID."""


def normalize_event(raw_event: EventRecord | dict[str, Any]) -> EventRecord:
    if isinstance(raw_event, EventRecord):
        return raw_event
    data = {key: value for key, value in raw_event.items() if key != "_id"}
    return EventRecord.model_validate(data)


def bound_events(
    events: Iterable[EventRecord],
    max_per_service: int = DEFAULT_MAX_EVENTS_PER_SERVICE,
    limit: int = DEFAULT_MAX_EVENTS_PER_QUERY,
) -> list[EventRecord]:
    """Keep at most `max_per_service` newest events per service, capped at `limit` total."""
    if max_per_service <= 0 or limit <= 0:
        raise ValueError("max_per_service and limit must be greater than zero")

    by_service: dict[str, list[EventRecord]] = defaultdict(list)
    for event in events:
        by_service[event.service].append(event)

    bounded: list[EventRecord] = []
    for service in sorted(by_service):
        newest_first = sorted(by_service[service], key=lambda e: -e.ts.timestamp())
        bounded.extend(newest_first[:max_per_service])

    if len(bounded) <= limit:
        return bounded

    # When total exceeds `limit`, keep the newest events across services after per-service capping.
    newest_overall = sorted(bounded, key=lambda e: -e.ts.timestamp())[:limit]
    return sorted(newest_overall, key=lambda e: (e.service, -e.ts.timestamp()))
