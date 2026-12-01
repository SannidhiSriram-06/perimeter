from datetime import datetime, timedelta, timezone

import boto3
from botocore.stub import ANY, Stubber
import pytest

from src.store.base import EventRecord


def test_dynamo_insert_event_sets_48h_expires_at() -> None:
    from src.store.dynamo import DynamoEventStore

    client = boto3.client("dynamodb", region_name="us-east-1")
    stubber = Stubber(client)
    ts = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    expected_expires = int(ts.timestamp()) + 48 * 3600

    stubber.add_response(
        "put_item",
        {},
        {
            "TableName": "perimeter-events",
            "Item": {
                "service": {"S": "checkout-service"},
                "sk": ANY,
                "ts": {"S": "2026-12-01T12:00:00.000000Z"},
                "event_type": {"S": "span"},
                "span_id": {"S": "sp-1"},
                "status_code": {"N": "500"},
                "duration_ms": {"N": "4200.5"},
                "payload": {"M": {"status_message": {"S": "timeout"}}},
                "incident_ids": {"L": []},
                "expires_at": {"N": str(expected_expires)},
            },
        },
    )

    store = DynamoEventStore(table_name="perimeter-events", client=client)
    with stubber:
        sk = store.insert_event(
            EventRecord(
                service="checkout-service",
                ts=ts,
                event_type="span",
                span_id="sp-1",
                status_code=500,
                duration_ms=4200.5,
                payload={"status_message": "timeout"},
            )
        )

    assert sk.startswith("2026-12-01T12:00:00.000000Z#")


def test_dynamo_insert_batch_chunks_25_and_retries_unprocessed() -> None:
    from src.store.dynamo import DynamoEventStore

    client = boto3.client("dynamodb", region_name="us-east-1")
    stubber = Stubber(client)
    ts = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    events = [
        EventRecord(
            service="checkout-service",
            ts=ts + timedelta(seconds=i),
            event_type="log",
            payload={"message": f"msg-{i}"},
        )
        for i in range(26)
    ]

    # First chunk of 25 returns 1 UnprocessedItems entry, retried, then second chunk of 1
    stubber.add_response(
        "batch_write_item",
        {
            "UnprocessedItems": {
                "perimeter-events": [
                    {
                        "PutRequest": {
                            "Item": {
                                "service": {"S": "checkout-service"},
                                "sk": {"S": "retry-sk"},
                            }
                        }
                    }
                ]
            }
        },
        {"RequestItems": {"perimeter-events": ANY}},
    )
    stubber.add_response(
        "batch_write_item",
        {"UnprocessedItems": {}},
        {"RequestItems": {"perimeter-events": ANY}},
    )
    stubber.add_response(
        "batch_write_item",
        {"UnprocessedItems": {}},
        {"RequestItems": {"perimeter-events": ANY}},
    )

    store = DynamoEventStore(table_name="perimeter-events", client=client)
    assert store.insert_batch([]) == 0
    with stubber:
        inserted = store.insert_batch(events)

    assert inserted == 26
    stubber.assert_no_pending_responses()


def test_dynamo_insert_batch_raises_if_unprocessed_items_persist() -> None:
    from src.store.dynamo import DynamoEventStore

    client = boto3.client("dynamodb", region_name="us-east-1")
    stubber = Stubber(client)
    unprocessed = {
        "perimeter-events": [{"PutRequest": {"Item": {"service": {"S": "svc"}, "sk": {"S": "k"}}}}]
    }
    for _ in range(5):
        stubber.add_response("batch_write_item", {"UnprocessedItems": unprocessed}, ANY)

    store = DynamoEventStore(table_name="perimeter-events", client=client)
    with stubber, pytest.raises(RuntimeError, match="unprocessed"):
        store.insert_batch([EventRecord(service="svc", event_type="log")])
