"""DynamoDB implementation of the Perimeter event store."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Sequence
from uuid import uuid4

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

from .base import EventRecord, EventStore

TTL_SECONDS = 48 * 3600
BATCH_WRITE_LIMIT = 25
MAX_BATCH_RETRIES = 5

_serializer = TypeSerializer()
_deserializer = TypeDeserializer()


def _to_dynamo_value(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _to_dynamo_value(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_to_dynamo_value(v) for v in value]
    return value


def _format_sk(ts: datetime, event_id: str | None = None) -> str:
    ts_utc = ts.astimezone(timezone.utc)
    suffix = event_id or uuid4().hex[:12]
    return f"{ts_utc.strftime('%Y-%m-%dT%H:%M:%S.%fZ')}#{suffix}"


def _serialize_record(record: EventRecord) -> tuple[str, dict[str, Any]]:
    sk = _format_sk(record.ts)
    expires_at = int(record.ts.timestamp()) + TTL_SECONDS
    raw: dict[str, Any] = {
        "service": record.service,
        "sk": sk,
        "ts": record.ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "event_type": record.event_type,
        "payload": _to_dynamo_value(record.payload),
        "incident_ids": list(record.incident_ids),
        "expires_at": expires_at,
    }
    for field in ("trace_id", "span_id", "parent_span_id", "status_code", "duration_ms", "severity"):
        val = getattr(record, field)
        if val is not None:
            raw[field] = _to_dynamo_value(val)
    return sk, {k: _serializer.serialize(v) for k, v in raw.items()}


class DynamoEventStore(EventStore):
    """AWS DynamoDB storage backend matching deploy/terraform/data.tf."""

    def __init__(
        self,
        table_name: str = "perimeter-events",
        client: Any = None,
    ) -> None:
        self.table_name = table_name
        self.client = client if client is not None else boto3.client("dynamodb")

    def insert_event(self, event: EventRecord) -> str:
        sk, item = _serialize_record(event)
        self.client.put_item(TableName=self.table_name, Item=item)
        return sk

    def insert_batch(self, events: Sequence[EventRecord]) -> int:
        if not events:
            return 0
        items = [_serialize_record(event)[1] for event in events]
        for start in range(0, len(items), BATCH_WRITE_LIMIT):
            chunk = items[start : start + BATCH_WRITE_LIMIT]
            request_items: dict[str, Any] = {
                self.table_name: [{"PutRequest": {"Item": item}} for item in chunk]
            }
            for _ in range(MAX_BATCH_RETRIES):
                response = self.client.batch_write_item(RequestItems=request_items)
                unprocessed = response.get("UnprocessedItems") or {}
                if not unprocessed.get(self.table_name):
                    request_items = {}
                    break
                request_items = {self.table_name: unprocessed[self.table_name]}
            if request_items:
                raise RuntimeError("DynamoDB batch_write_item left unprocessed items after retries")
        return len(items)

    def fetch_events(
        self,
        services: Sequence[str],
        window_minutes: int = 15,
        end_time: datetime | None = None,
    ) -> list[EventRecord]:
        raise NotImplementedError("fetch_events will be implemented in stage 3")

    def fetch_window(
        self,
        window_minutes: int = 15,
        end_time: datetime | None = None,
    ) -> list[EventRecord]:
        raise NotImplementedError("fetch_window will be implemented in stage 3")

    def fetch_by_incident(self, incident_id: str) -> list[EventRecord]:
        raise NotImplementedError("fetch_by_incident will be implemented in stage 3")
