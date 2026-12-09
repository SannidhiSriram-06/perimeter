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
        stubber.add_response("batch_write_item", {"UnprocessedItems": unprocessed}, {"RequestItems": ANY})

    store = DynamoEventStore(table_name="perimeter-events", client=client)
    with stubber, pytest.raises(RuntimeError, match="unprocessed"):
        store.insert_batch([EventRecord(service="svc", event_type="log")])


def test_dynamo_fetch_events_paginates_per_service() -> None:
    from src.store.dynamo import DynamoEventStore

    client = boto3.client("dynamodb", region_name="us-east-1")
    stubber = Stubber(client)
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    ts1 = (now - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    ts2 = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    # Page 1 for checkout-service returns 1 item + LastEvaluatedKey
    stubber.add_response(
        "query",
        {
            "Items": [
                {
                    "service": {"S": "checkout-service"},
                    "sk": {"S": f"{ts2}#1"},
                    "ts": {"S": ts2},
                    "event_type": {"S": "span"},
                    "span_id": {"S": "sp-2"},
                    "status_code": {"N": "200"},
                    "duration_ms": {"N": "12.5"},
                    "payload": {"M": {}},
                    "incident_ids": {"L": []},
                    "expires_at": {"N": "1800000000"},
                }
            ],
            "LastEvaluatedKey": {"service": {"S": "checkout-service"}, "sk": {"S": f"{ts2}#1"}},
        },
        {
            "TableName": "perimeter-events",
            "KeyConditionExpression": "#svc = :svc AND sk BETWEEN :start_sk AND :end_sk",
            "ExpressionAttributeNames": {"#svc": "service"},
            "ExpressionAttributeValues": ANY,
            "ScanIndexForward": False,
        },
    )
    # Page 2 for checkout-service
    stubber.add_response(
        "query",
        {
            "Items": [
                {
                    "service": {"S": "checkout-service"},
                    "sk": {"S": f"{ts1}#2"},
                    "ts": {"S": ts1},
                    "event_type": {"S": "span"},
                    "span_id": {"S": "sp-1"},
                    "status_code": {"N": "500"},
                    "duration_ms": {"N": "4200.0"},
                    "payload": {"M": {}},
                    "incident_ids": {"L": []},
                    "expires_at": {"N": "1800000000"},
                }
            ]
        },
        {
            "TableName": "perimeter-events",
            "KeyConditionExpression": "#svc = :svc AND sk BETWEEN :start_sk AND :end_sk",
            "ExpressionAttributeNames": {"#svc": "service"},
            "ExpressionAttributeValues": ANY,
            "ScanIndexForward": False,
            "ExclusiveStartKey": {"service": {"S": "checkout-service"}, "sk": {"S": f"{ts2}#1"}},
        },
    )

    store = DynamoEventStore(table_name="perimeter-events", client=client)
    assert store.fetch_events([], window_minutes=15, end_time=now) == []
    with stubber:
        events = store.fetch_events(["checkout-service"], window_minutes=15, end_time=now)

    assert [e.span_id for e in events] == ["sp-1", "sp-2"]
    assert events[0].status_code == 500
    assert events[1].duration_ms == pytest.approx(12.5)
    stubber.assert_no_pending_responses()


def test_dynamo_fetch_window_and_by_incident_with_pagination() -> None:
    from src.store.dynamo import DynamoEventStore

    client = boto3.client("dynamodb", region_name="us-east-1")
    stubber = Stubber(client)
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    ts1 = (now - timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    ts2 = (now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    # fetch_window scan page 1 + page 2
    stubber.add_response(
        "scan",
        {
            "Items": [
                {
                    "service": {"S": "b-svc"},
                    "sk": {"S": f"{ts1}#1"},
                    "ts": {"S": ts1},
                    "event_type": {"S": "log"},
                    "payload": {"M": {"message": {"S": "err"}}},
                    "incident_ids": {"L": [{"S": "inc-9"}]},
                    "expires_at": {"N": "1800000000"},
                }
            ],
            "LastEvaluatedKey": {"service": {"S": "b-svc"}, "sk": {"S": f"{ts1}#1"}},
        },
        {
            "TableName": "perimeter-events",
            "FilterExpression": "ts BETWEEN :start_ts AND :end_ts",
            "ExpressionAttributeValues": ANY,
        },
    )
    stubber.add_response(
        "scan",
        {
            "Items": [
                {
                    "service": {"S": "a-svc"},
                    "sk": {"S": f"{ts2}#2"},
                    "ts": {"S": ts2},
                    "event_type": {"S": "span"},
                    "span_id": {"S": "sp-a"},
                    "payload": {"M": {}},
                    "incident_ids": {"L": []},
                    "expires_at": {"N": "1800000000"},
                }
            ]
        },
        {
            "TableName": "perimeter-events",
            "FilterExpression": "ts BETWEEN :start_ts AND :end_ts",
            "ExpressionAttributeValues": ANY,
            "ExclusiveStartKey": {"service": {"S": "b-svc"}, "sk": {"S": f"{ts1}#1"}},
        },
    )

    # fetch_by_incident scan
    stubber.add_response(
        "scan",
        {
            "Items": [
                {
                    "service": {"S": "b-svc"},
                    "sk": {"S": f"{ts1}#1"},
                    "ts": {"S": ts1},
                    "event_type": {"S": "log"},
                    "payload": {"M": {"message": {"S": "err"}}},
                    "incident_ids": {"L": [{"S": "inc-9"}]},
                    "expires_at": {"N": "1800000000"},
                }
            ]
        },
        {
            "TableName": "perimeter-events",
            "FilterExpression": "contains(incident_ids, :inc_id)",
            "ExpressionAttributeValues": {":inc_id": {"S": "inc-9"}},
        },
    )

    store = DynamoEventStore(table_name="perimeter-events", client=client)
    with stubber:
        window_events = store.fetch_window(window_minutes=15, end_time=now)
        inc_events = store.fetch_by_incident("inc-9")

    assert [e.service for e in window_events] == ["a-svc", "b-svc"]
    assert len(inc_events) == 1
    assert inc_events[0].incident_ids == ["inc-9"]
    stubber.assert_no_pending_responses()


def test_provider_selects_dynamo_store_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.store.dynamo import DynamoEventStore
    from src.store.provider import get_store, reset_store_cache

    reset_store_cache()
    monkeypatch.setenv("PERIMETER_EVENT_STORE", "dynamodb")
    monkeypatch.setenv("PERIMETER_DYNAMO_TABLE", "custom-perimeter-events")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")

    store = get_store()
    try:
        assert isinstance(store, DynamoEventStore)
        assert store.table_name == "custom-perimeter-events"
        assert get_store() is store
    finally:
        reset_store_cache()


def _make_dynamo_item(service: str, ts: datetime, idx: int) -> dict[str, dict[str, str]]:
    ts_str = ts.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return {
        "service": {"S": service},
        "sk": {"S": f"{ts_str}#{idx}"},
        "ts": {"S": ts_str},
        "event_type": {"S": "log"},
        "payload": {"M": {}},
        "incident_ids": {"L": []},
        "expires_at": {"N": "1800000000"},
    }


def test_dynamo_noisy_service_survives_fetch_window_and_fetch_events() -> None:
    from src.store.dynamo import DynamoEventStore

    client = boto3.client("dynamodb", region_name="us-east-1")
    stubber = Stubber(client)
    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)

    # 3,000 noisy items (newest at i=0) + 5 + 5 quiet items
    noisy_items = [
        _make_dynamo_item("aaa-noisy", now - timedelta(milliseconds=i), i)
        for i in range(3_000)
    ]
    quiet_1 = [
        _make_dynamo_item("zzz-quiet-1", now - timedelta(minutes=5, seconds=i), i)
        for i in range(5)
    ]
    quiet_2 = [
        _make_dynamo_item("zzz-quiet-2", now - timedelta(minutes=6, seconds=i), i)
        for i in range(5)
    ]

    # fetch_window: page 1 has 2,000 noisy items; page 2 has remaining 1,000 noisy + 5 + 5 quiet
    stubber.add_response(
        "scan",
        {
            "Items": noisy_items[:2_000],
            "LastEvaluatedKey": {"service": {"S": "aaa-noisy"}, "sk": noisy_items[1_999]["sk"]},
        },
        {
            "TableName": "perimeter-events",
            "FilterExpression": "ts BETWEEN :start_ts AND :end_ts",
            "ExpressionAttributeValues": ANY,
        },
    )
    stubber.add_response(
        "scan",
        {"Items": noisy_items[2_000:] + quiet_1 + quiet_2},
        {
            "TableName": "perimeter-events",
            "FilterExpression": "ts BETWEEN :start_ts AND :end_ts",
            "ExpressionAttributeValues": ANY,
            "ExclusiveStartKey": {"service": {"S": "aaa-noisy"}, "sk": noisy_items[1_999]["sk"]},
        },
    )

    # fetch_events: queries newest-first (ScanIndexForward=False) and caps noisy service at 500
    stubber.add_response(
        "query",
        {
            "Items": noisy_items[:500],
            "LastEvaluatedKey": {"service": {"S": "aaa-noisy"}, "sk": noisy_items[499]["sk"]},
        },
        {
            "TableName": "perimeter-events",
            "KeyConditionExpression": "#svc = :svc AND sk BETWEEN :start_sk AND :end_sk",
            "ExpressionAttributeNames": {"#svc": "service"},
            "ExpressionAttributeValues": ANY,
            "ScanIndexForward": False,
        },
    )
    stubber.add_response(
        "query",
        {"Items": quiet_1},
        {
            "TableName": "perimeter-events",
            "KeyConditionExpression": "#svc = :svc AND sk BETWEEN :start_sk AND :end_sk",
            "ExpressionAttributeNames": {"#svc": "service"},
            "ExpressionAttributeValues": ANY,
            "ScanIndexForward": False,
        },
    )
    stubber.add_response(
        "query",
        {"Items": quiet_2},
        {
            "TableName": "perimeter-events",
            "KeyConditionExpression": "#svc = :svc AND sk BETWEEN :start_sk AND :end_sk",
            "ExpressionAttributeNames": {"#svc": "service"},
            "ExpressionAttributeValues": ANY,
            "ScanIndexForward": False,
        },
    )

    store = DynamoEventStore(table_name="perimeter-events", client=client)
    with stubber:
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

    stubber.assert_no_pending_responses()
