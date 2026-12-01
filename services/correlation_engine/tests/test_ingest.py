from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.ingest.otlp import parse_otlp_logs, parse_otlp_traces


def test_parse_otlp_traces_two_service_cascade() -> None:
    payload = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "checkout-service"}}
                    ]
                },
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
                                "spanId": "span-co-1",
                                "parentSpanId": "",
                                "name": "POST /checkout",
                                "startTimeUnixNano": "1733097600000000000",
                                "endTimeUnixNano": "1733097604200000000",
                                "attributes": [
                                    {"key": "http.status_code", "value": {"intValue": "500"}},
                                    {"key": "http.method", "value": {"stringValue": "POST"}},
                                ],
                                "status": {"code": 2, "message": "upstream timeout"},
                            }
                        ]
                    }
                ],
            },
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "payment-gateway"}}
                    ]
                },
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
                                "spanId": "span-pg-2",
                                "parentSpanId": "span-co-1",
                                "name": "POST /charge",
                                "startTimeUnixNano": 1733097600100000000,
                                "endTimeUnixNano": 1733097604100000000,
                                "attributes": [
                                    {"key": "http.status_code", "value": {"intValue": 504}},
                                ],
                                "status": {"code": "STATUS_CODE_ERROR", "message": "gateway timeout"},
                            }
                        ]
                    }
                ],
            },
        ]
    }

    records = parse_otlp_traces(payload)

    assert len(records) == 2

    co = records[0]
    assert co.service == "checkout-service"
    assert co.event_type == "span"
    assert co.trace_id == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert co.span_id == "span-co-1"
    assert co.parent_span_id is None
    assert co.status_code == 500
    assert co.duration_ms == pytest.approx(4200.0)
    assert co.severity == "ERROR"
    assert co.payload["status_message"] == "upstream timeout"
    assert co.payload["name"] == "POST /checkout"
    assert co.ts == datetime.fromtimestamp(1733097600, tz=timezone.utc)

    pg = records[1]
    assert pg.service == "payment-gateway"
    assert pg.parent_span_id == "span-co-1"
    assert pg.status_code == 504
    assert pg.duration_ms == pytest.approx(4000.0)
    assert pg.severity == "ERROR"


def test_parse_otlp_logs_extracts_service_severity_and_body() -> None:
    payload = {
        "resourceLogs": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "payment-gateway"}}
                    ]
                },
                "scopeLogs": [
                    {
                        "logRecords": [
                            {
                                "timeUnixNano": "1733097602000000000",
                                "severityNumber": 17,
                                "severityText": "ERROR",
                                "body": {"stringValue": "bank-network socket timeout"},
                                "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
                                "spanId": "span-pg-2",
                                "attributes": [
                                    {"key": "attempt", "value": {"intValue": "2"}},
                                ],
                            },
                            {
                                "observedTimeUnixNano": "1733097603000000000",
                                "severityNumber": 9,
                                "body": {"stringValue": "retrying request"},
                            },
                        ]
                    }
                ],
            }
        ]
    }

    records = parse_otlp_logs(payload)

    assert len(records) == 2
    assert records[0].service == "payment-gateway"
    assert records[0].event_type == "log"
    assert records[0].severity == "ERROR"
    assert records[0].trace_id == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert records[0].span_id == "span-pg-2"
    assert records[0].payload["message"] == "bank-network socket timeout"
    assert records[0].payload["attributes"] == {"attempt": 2}
    assert records[0].ts == datetime.fromtimestamp(1733097602, tz=timezone.utc)

    assert records[1].severity == "INFO"
    assert records[1].payload["message"] == "retrying request"


def test_parse_otlp_empty_and_malformed_payloads() -> None:
    assert parse_otlp_traces({"resourceSpans": []}) == []
    assert parse_otlp_logs({"resourceLogs": []}) == []

    with pytest.raises(ValueError, match="resourceSpans"):
        parse_otlp_traces({})

    with pytest.raises(ValueError, match="resourceLogs"):
        parse_otlp_logs({"resourceLogs": "invalid"})

    with pytest.raises(ValueError, match="service.name"):
        parse_otlp_traces({"resourceSpans": [{"resource": {"attributes": []}, "scopeSpans": [{"spans": [{"spanId": "s1"}]}]}]})

    with pytest.raises(ValueError, match="JSON object"):
        parse_otlp_traces([])

    with pytest.raises(ValueError, match="startTimeUnixNano"):
        parse_otlp_traces(
            {
                "resourceSpans": [
                    {
                        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "web"}}]},
                        "scopeSpans": [{"spans": [{"spanId": "s1", "startTimeUnixNano": "not-a-number"}]}],
                    }
                ]
            }
        )


def test_parse_otlp_attribute_types_and_severity_numbers() -> None:
    payload = {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "api"}}]},
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "spanId": "s1",
                                "attributes": [
                                    {"key": "http.response.status_code", "value": {"intValue": 200}},
                                    {"key": "latency", "value": {"doubleValue": 12.5}},
                                    {"key": "ok", "value": {"boolValue": True}},
                                    {"key": "tags", "value": {"arrayValue": {"values": [{"stringValue": "a"}]}}},
                                    {"key": "meta", "value": {"kvlistValue": {"values": [{"key": "k", "value": {"stringValue": "v"}}]}}},
                                ],
                            }
                        ]
                    }
                ],
            }
        ]
    }
    records = parse_otlp_traces(payload)
    assert len(records) == 1
    assert records[0].status_code == 200
    assert records[0].severity is None
    attrs = records[0].payload["attributes"]
    assert attrs["latency"] == pytest.approx(12.5)
    assert attrs["ok"] is True
    assert attrs["tags"] == ["a"]
    assert attrs["meta"] == {"k": "v"}

    log_payload = {
        "resourceLogs": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "api"}}]},
                "scopeLogs": [
                    {
                        "logRecords": [
                            {"severityNumber": 21, "body": {"stringValue": "fatal"}},
                            {"severityNumber": 17, "body": {"stringValue": "err"}},
                            {"severityNumber": 13, "body": {"stringValue": "warn"}},
                            {"severityNumber": 5, "body": {"stringValue": "dbg"}},
                            {"severityNumber": 1, "body": {"stringValue": "trc"}},
                        ]
                    }
                ],
            }
        ]
    }
    logs = parse_otlp_logs(log_payload)
    assert [log.severity for log in logs] == ["FATAL", "ERROR", "WARN", "DEBUG", "TRACE"]


def _test_ingest_client():
    from src.ingest.routes import get_ingest_store, router
    from src.store import InMemoryEventStore

    store = InMemoryEventStore()
    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_ingest_store] = lambda: store
    return TestClient(test_app), store


def test_ingest_routes_accept_traces_and_logs() -> None:
    client, store = _test_ingest_client()

    trace_resp = client.post(
        "/v1/traces",
        json={
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [{"key": "service.name", "value": {"stringValue": "frontend-proxy"}}]
                    },
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "traceId": "t-1",
                                    "spanId": "s-1",
                                    "startTimeUnixNano": "1733097600000000000",
                                    "endTimeUnixNano": "1733097600150000000",
                                    "attributes": [
                                        {"key": "http.status_code", "value": {"intValue": 200}},
                                    ],
                                }
                            ]
                        }
                    ],
                },
                {
                    "resource": {
                        "attributes": [{"key": "service.name", "value": {"stringValue": "checkout-service"}}]
                    },
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "traceId": "t-1",
                                    "spanId": "s-2",
                                    "parentSpanId": "s-1",
                                    "startTimeUnixNano": "1733097600020000000",
                                    "endTimeUnixNano": "1733097600120000000",
                                    "attributes": [
                                        {"key": "http.status_code", "value": {"intValue": 500}},
                                    ],
                                }
                            ]
                        }
                    ],
                },
            ]
        },
    )
    assert trace_resp.status_code == 200
    assert trace_resp.json() == {"accepted": 2}

    log_resp = client.post(
        "/v1/logs",
        json={
            "resourceLogs": [
                {
                    "resource": {
                        "attributes": [{"key": "service.name", "value": {"stringValue": "checkout-service"}}]
                    },
                    "scopeLogs": [
                        {
                            "logRecords": [
                                {
                                    "timeUnixNano": "1733097600050000000",
                                    "severityText": "ERROR",
                                    "body": {"stringValue": "payment failed"},
                                }
                            ]
                        }
                    ],
                }
            ]
        },
    )
    assert log_resp.status_code == 200
    assert log_resp.json() == {"accepted": 1}
    assert len(store.events) == 3


def test_ingest_routes_reject_malformed_and_oversized_bodies(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.ingest import routes

    client, _ = _test_ingest_client()

    bad_json = client.post("/v1/traces", content=b"{not-json", headers={"Content-Type": "application/json"})
    assert bad_json.status_code == 400

    bad_trace_shape = client.post("/v1/traces", json={"wrong": []})
    assert bad_trace_shape.status_code == 400

    bad_logs_shape = client.post("/v1/logs", json={"resourceLogs": "bad"})
    assert bad_logs_shape.status_code == 400

    monkeypatch.setattr(routes, "MAX_BODY_BYTES", 32)
    too_big = client.post("/v1/traces", json={"resourceSpans": [{"extra": "x" * 64}]})
    assert too_big.status_code == 413

    monkeypatch.setattr(routes, "MAX_BODY_BYTES", 2 * 1024 * 1024)
    monkeypatch.setattr(routes, "MAX_RECORDS_PER_REQUEST", 1)
    too_many = client.post(
        "/v1/logs",
        json={
            "resourceLogs": [
                {
                    "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "api"}}]},
                    "scopeLogs": [{"logRecords": [{"body": {"stringValue": "a"}}, {"body": {"stringValue": "b"}}]}],
                }
            ]
        },
    )
    assert too_many.status_code == 413
