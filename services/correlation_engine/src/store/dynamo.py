"""DynamoDB implementation of the Perimeter event store."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Sequence
from uuid import uuid4

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

from .base import (
    DEFAULT_MAX_EVENTS_PER_QUERY,
    DEFAULT_MAX_EVENTS_PER_SERVICE,
    EventRecord,
    EventStore,
    bound_events,
    time_window,
)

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


def _from_dynamo_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == int(value) else float(value)
    if isinstance(value, dict):
        return {k: _from_dynamo_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_from_dynamo_value(v) for v in value]
    return value


def _deserialize_item(item: dict[str, Any]) -> EventRecord:
    plain = {
        key: _from_dynamo_value(_deserializer.deserialize(val))
        for key, val in item.items()
        if key not in ("sk", "expires_at")
    }
    return EventRecord.model_validate(plain)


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

    def _paginate(
        self,
        method_name: str,
        params: dict[str, Any],
        limit: int | None = None,
    ) -> list[EventRecord]:
        items: list[EventRecord] = []
        call_params = dict(params)
        method = getattr(self.client, method_name)
        while True:
            response = method(**call_params)
            for item in response.get("Items", []):
                items.append(_deserialize_item(item))
                if limit is not None and len(items) >= limit:
                    return items
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            call_params["ExclusiveStartKey"] = last_key
        return items

    def fetch_events(
        self,
        services: Sequence[str],
        window_minutes: int = 15,
        end_time: datetime | None = None,
        max_per_service: int = DEFAULT_MAX_EVENTS_PER_SERVICE,
        limit: int = DEFAULT_MAX_EVENTS_PER_QUERY,
    ) -> list[EventRecord]:
        start, end = time_window(window_minutes, end_time)
        if not services:
            return []

        start_sk = start.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        end_sk = f"{end.strftime('%Y-%m-%dT%H:%M:%S.%fZ')}#~"

        results: list[EventRecord] = []
        for service in dict.fromkeys(services):
            results.extend(
                self._paginate(
                    "query",
                    {
                        "TableName": self.table_name,
                        "KeyConditionExpression": "#svc = :svc AND sk BETWEEN :start_sk AND :end_sk",
                        "ExpressionAttributeNames": {"#svc": "service"},
                        "ExpressionAttributeValues": {
                            ":svc": {"S": service},
                            ":start_sk": {"S": start_sk},
                            ":end_sk": {"S": end_sk},
                        },
                        "ScanIndexForward": False,
                    },
                    limit=max_per_service,
                )
            )
        return bound_events(results, max_per_service=max_per_service, limit=limit)

    def fetch_window(
        self,
        window_minutes: int = 15,
        end_time: datetime | None = None,
        max_per_service: int = DEFAULT_MAX_EVENTS_PER_SERVICE,
        limit: int = DEFAULT_MAX_EVENTS_PER_QUERY,
    ) -> list[EventRecord]:
        start, end = time_window(window_minutes, end_time)
        start_ts = start.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        end_ts = end.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

        results = self._paginate(
            "scan",
            {
                "TableName": self.table_name,
                "FilterExpression": "ts BETWEEN :start_ts AND :end_ts",
                "ExpressionAttributeValues": {
                    ":start_ts": {"S": start_ts},
                    ":end_ts": {"S": end_ts},
                },
            },
        )
        filtered = [event for event in results if start <= event.ts <= end]
        return bound_events(filtered, max_per_service=max_per_service, limit=limit)

    def fetch_by_incident(self, incident_id: str) -> list[EventRecord]:
        results = self._paginate(
            "scan",
            {
                "TableName": self.table_name,
                "FilterExpression": "contains(incident_ids, :inc_id)",
                "ExpressionAttributeValues": {":inc_id": {"S": incident_id}},
            },
        )
        return sorted(results, key=lambda event: -event.ts.timestamp())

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
        start_sk = start.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        end_sk = f"{end.strftime('%Y-%m-%dT%H:%M:%S.%fZ')}#~"
        tagged = 0
        for service in dict.fromkeys(services):
            resp = self.client.query(
                TableName=self.table_name,
                KeyConditionExpression="#svc = :svc AND sk BETWEEN :start_sk AND :end_sk",
                ExpressionAttributeNames={"#svc": "service"},
                ExpressionAttributeValues={
                    ":svc": {"S": service},
                    ":start_sk": {"S": start_sk},
                    ":end_sk": {"S": end_sk},
                },
            )
            for item in resp.get("Items", []):
                record = _deserialize_item(item)
                if incident_id not in record.incident_ids:
                    updated = [*record.incident_ids, incident_id]
                    self.client.update_item(
                        TableName=self.table_name,
                        Key={"service": item["service"], "sk": item["sk"]},
                        UpdateExpression="SET incident_ids = :ids",
                        ExpressionAttributeValues={":ids": _serializer.serialize(updated)},
                    )
                    tagged += 1
        return tagged
