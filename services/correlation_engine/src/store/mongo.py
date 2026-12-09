from datetime import datetime
from typing import Any, Sequence

from pymongo import MongoClient

from .base import (
    DEFAULT_MAX_EVENTS_PER_QUERY,
    DEFAULT_MAX_EVENTS_PER_SERVICE,
    EventRecord,
    EventStore,
    bound_events,
    time_window,
)


class MongoEventStore(EventStore):
    """MongoDB implementation of the Perimeter event store."""

    def __init__(
        self,
        uri: str = "mongodb://127.0.0.1:27017",
        db_name: str = "perimeter_events",
        server_selection_timeout_ms: int = 2_000,
    ) -> None:
        self.client: MongoClient[dict[str, Any]] = MongoClient(
            uri,
            serverSelectionTimeoutMS=server_selection_timeout_ms,
            tz_aware=True,
        )
        self.collection = self.client[db_name]["events"]

    def insert_event(self, event: EventRecord) -> str:
        result = self.collection.insert_one(event.model_dump(mode="python"))
        return str(result.inserted_id)

    def insert_batch(self, events: Sequence[EventRecord]) -> int:
        if not events:
            return 0
        result = self.collection.insert_many(
            [event.model_dump(mode="python") for event in events]
        )
        return len(result.inserted_ids)

    def _fetch_per_service(
        self,
        services: Sequence[str],
        start: datetime,
        end: datetime,
        max_per_service: int,
    ) -> list[EventRecord]:
        records: list[EventRecord] = []
        for service in services:
            query = {"service": service, "ts": {"$gte": start, "$lte": end}}
            documents = self.collection.find(query).sort([("ts", -1)]).limit(max_per_service)
            records.extend(EventRecord.model_validate(self._without_id(doc)) for doc in documents)
        return records

    def fetch_events(
        self,
        services: Sequence[str],
        window_minutes: int = 15,
        end_time: datetime | None = None,
        max_per_service: int = DEFAULT_MAX_EVENTS_PER_SERVICE,
        limit: int = DEFAULT_MAX_EVENTS_PER_QUERY,
    ) -> list[EventRecord]:
        if max_per_service <= 0 or limit <= 0:
            raise ValueError("max_per_service and limit must be greater than zero")
        if not services:
            time_window(window_minutes, end_time)
            return []

        start, end = time_window(window_minutes, end_time)
        records = self._fetch_per_service(
            list(dict.fromkeys(services)), start, end, max_per_service
        )
        return bound_events(records, max_per_service=max_per_service, limit=limit)

    def fetch_window(
        self,
        window_minutes: int = 15,
        end_time: datetime | None = None,
        max_per_service: int = DEFAULT_MAX_EVENTS_PER_SERVICE,
        limit: int = DEFAULT_MAX_EVENTS_PER_QUERY,
    ) -> list[EventRecord]:
        if max_per_service <= 0 or limit <= 0:
            raise ValueError("max_per_service and limit must be greater than zero")
        start, end = time_window(window_minutes, end_time)
        services = sorted(
            self.collection.distinct("service", {"ts": {"$gte": start, "$lte": end}})
        )
        records = self._fetch_per_service(services, start, end, max_per_service)
        return bound_events(records, max_per_service=max_per_service, limit=limit)

    def fetch_by_incident(self, incident_id: str) -> list[EventRecord]:
        query = {"incident_ids": incident_id}
        documents = self.collection.find(query).sort("ts", -1)
        return [EventRecord.model_validate(self._without_id(doc)) for doc in documents]

    def tag_incident(
        self,
        incident_id: str,
        services: Sequence[str],
        window_minutes: int = 15,
        end_time: datetime | None = None,
    ) -> int:
        start, end = time_window(window_minutes, end_time)
        if not services:
            return 0
        result = self.collection.update_many(
            {"service": {"$in": list(services)}, "ts": {"$gte": start, "$lte": end}},
            {"$addToSet": {"incident_ids": incident_id}},
        )
        return int(result.modified_count)

    def close(self) -> None:
        self.client.close()

    @staticmethod
    def _without_id(document: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in document.items() if key != "_id"}
