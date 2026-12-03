"""Tests for the HTTP interface (POST /correlate, GET /health)."""

import time

import pytest
from fastapi.testclient import TestClient

from src.api import app
from src.store import reset_store_cache

client = TestClient(app)


@pytest.fixture(autouse=True)
def _empty_store(monkeypatch: pytest.MonkeyPatch):
    """Every test starts with a new, empty in-memory event store and mock data allowed."""
    monkeypatch.delenv("PERIMETER_EVENT_STORE", raising=False)
    monkeypatch.setenv("PERIMETER_ALLOW_MOCK", "true")
    monkeypatch.delenv("PERIMETER_ENGINE_TOKEN", raising=False)
    monkeypatch.delenv("PERIMETER_LLM_BASE_URL", raising=False)
    reset_store_cache()
    yield
    reset_store_cache()


def test_health() -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_correlate_uses_mock_spans_when_none_given() -> None:
    body = client.post("/correlate", json={"service": "checkout-service"}).json()
    assert body["origin_service"] == "checkout-service"
    assert body["impacted_services"] == [
        "checkout-service",
        "payment-gateway",
        "inventory-service",
        "bank-network",
    ]
    assert body["total_impacted"] == 4


def test_correlate_builds_graph_from_posted_spans() -> None:
    spans = [
        {"span_id": "a", "parent_span_id": None, "service_name": "web"},
        {"span_id": "b", "parent_span_id": "a", "service_name": "api"},
    ]
    body = client.post("/correlate", json={"service": "web", "spans": spans}).json()
    assert body["impacted_services"] == ["web", "api"]


def test_correlate_unknown_service_is_empty() -> None:
    body = client.post("/correlate", json={"service": "nope"}).json()
    assert body["impacted_services"] == []


def test_correlate_rejects_bad_input() -> None:
    assert client.post("/correlate", json={"service": ""}).status_code == 422
    assert client.post("/correlate", json={"service": "a", "max_depth": -1}).status_code == 422
    assert client.post("/correlate", json={}).status_code == 422


# --- POST /draft ---------------------------------------------------------------------------------------


def _draft_client(response):
    from src.api import app, llm_client
    from src.llm import ScriptedClient

    scripted = ScriptedClient(response)
    app.dependency_overrides[llm_client] = lambda: scripted
    return scripted


def _good_draft(system: str, user: str) -> str:
    import json

    context = json.loads(user.split("<context>")[1].split("</context>")[0])
    return json.dumps(
        {
            "incident_id": context["incident_id"],
            "hypothesis": {
                "root_cause_service": "bank-network",
                "cascade_path": ["checkout-service", "payment-gateway", "bank-network"],
                "summary": "bank-network timed out, which stalled payment-gateway and checkout-service.",
                "confidence": "medium",
            },
            "claims": [
                {"id": "c1", "type": "status_code", "text": "bank-network returned 504", "evidence_ids": ["span-bn-04"],
                 "service": "bank-network", "status_code": 504, "source": None, "target": None, "value": None, "unit": None, "timestamp": None},
            ],
            "postmortem": {"summary": "s", "impact": "i", "timeline": [], "contributing_factors": [], "next_steps": []},
        }
    )


def test_draft_endpoint_returns_a_checked_draft() -> None:
    from src.api import app

    scripted = _draft_client(_good_draft)
    try:
        body = client.post(
            "/draft", json={"incident_id": "inc-1", "alertname": "HighLatency", "service": "checkout-service"}
        ).json()
    finally:
        app.dependency_overrides.clear()
    assert body["status"] == "ok"
    assert body["draft"]["hypothesis"]["root_cause_service"] == "bank-network"
    assert body["validation"]["claims"][0]["supported"] is True
    # the model saw the incident's blast radius (callers and callees) and none of the unrelated services
    context = scripted.calls[0][1]
    assert "bank-network" in context and "frontend-proxy" in context
    assert "recommendation-engine" not in context


def test_draft_endpoint_reports_a_model_failure_without_erroring() -> None:
    from src.api import app
    from src.llm import LLMError

    def fail(system: str, user: str) -> str:
        raise LLMError("no credentials")

    _draft_client(fail)
    try:
        response = client.post("/draft", json={"incident_id": "inc-1", "service": "checkout-service"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["status"] == "llm_error"
    assert response.json()["draft"] is None


def test_draft_endpoint_sends_ranked_logs_and_metrics_to_the_model() -> None:
    seen = {}

    def spy(system: str, user: str) -> str:
        seen["user"] = user
        return _good_draft(system, user)

    scripted = _draft_client(spy)
    with TestClient(app) as client:
        response = client.post("/draft", json={"incident_id": "inc-1", "service": "checkout-service", "token_budget": 3000})
    assert response.status_code == 200
    assert scripted.calls
    assert "log-bn-01" in seen["user"]
    assert "met-bn-01" in seen["user"]
    assert "recommendation-engine" not in seen["user"]


def test_draft_endpoint_rejects_a_budget_below_the_floor() -> None:
    _draft_client(_good_draft)
    with TestClient(app) as client:
        assert client.post("/draft", json={"incident_id": "i", "service": "checkout-service", "token_budget": 10}).status_code == 422


def test_draft_endpoint_422_when_budget_cannot_hold_the_blast_radius(monkeypatch) -> None:
    import src.api as api

    def too_small(*args, **kwargs):
        raise ValueError("token_budget 500 is too small")

    _draft_client(_good_draft)
    monkeypatch.setattr(api, "compress", too_small)
    with TestClient(app) as client:
        assert client.post("/draft", json={"incident_id": "i", "service": "checkout-service"}).status_code == 422


@pytest.mark.parametrize(
    "field,item",
    [
        ("spans", {"span_id": ["not", "a", "string"], "service_name": "a"}),
        ("spans", {"span_id": "s", "service_name": "a", "status_code": "five hundred"}),
        ("spans", {"span_id": "s", "service_name": "a", "duration_ms": "abc"}),
        ("logs", {"id": 5, "service": "a"}),
        ("metrics", {"id": "m", "service": "a", "value": "high"}),
    ],
)
def test_malformed_telemetry_is_a_422_not_a_500(field, item) -> None:
    body = {"incident_id": "i", "service": "a", field: [item]}
    assert client.post("/draft", json=body).status_code == 422


def test_correlate_rejects_malformed_spans() -> None:
    assert client.post("/correlate", json={"service": "a", "spans": [{"span_id": [1]}]}).status_code == 422


def test_telemetry_lists_are_capped() -> None:
    too_many = [{"span_id": f"s{i}", "service_name": "a"} for i in range(2_001)]
    assert client.post("/correlate", json={"service": "a", "spans": too_many}).status_code == 422


def test_extra_span_attributes_are_kept() -> None:
    spans = [
        {"span_id": "p", "service_name": "a", "attributes": {"k": "v"}},
        {"span_id": "c", "parent_span_id": "p", "service_name": "b", "attributes": {"k": "v"}},
    ]
    res = client.post("/correlate", json={"service": "a", "spans": spans})
    assert res.status_code == 200 and res.json()["impacted_services"] == ["a", "b"]


# --- Live telemetry ------------------------------------------------------------------------------------


def _resource_spans(service: str, span_id: str, parent_id: str, status: int | None = 200, timed: bool = True) -> dict:
    end = time.time_ns() - 1_000_000_000
    span = {"traceId": "a" * 32, "spanId": span_id, "parentSpanId": parent_id, "name": "call"}
    span["endTimeUnixNano"] = str(end)
    if timed:
        span["startTimeUnixNano"] = str(end - 200_000_000)
    if status is not None:
        span["attributes"] = [{"key": "http.status_code", "value": {"intValue": str(status)}}]
    return {
        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": service}}]},
        "scopeSpans": [{"spans": [span]}],
    }


def _ingest_live_trace() -> None:
    """web -> checkout-service -> ledger. `ledger` exists in no mock fixture, so seeing it proves live data was used."""
    body = {
        "resourceSpans": [
            _resource_spans("web", "1" * 16, ""),
            _resource_spans("checkout-service", "2" * 16, "1" * 16),
            _resource_spans("ledger", "3" * 16, "2" * 16, status=None, timed=False),
        ]
    }
    assert client.post("/v1/traces", json=body).json() == {"accepted": 3}


def test_ingest_routes_are_mounted() -> None:
    assert client.post("/v1/traces", json={"resourceSpans": []}).status_code == 200
    assert client.post("/v1/logs", json={"resourceLogs": []}).status_code == 200


def test_correlate_uses_ingested_spans_and_says_live() -> None:
    before = client.post("/correlate", json={"service": "checkout-service"}).json()
    _ingest_live_trace()
    after = client.post("/correlate", json={"service": "checkout-service"}).json()
    assert before["telemetry_source"] == "mock"
    assert after["telemetry_source"] == "live"
    assert after["impacted_services"] == ["checkout-service", "ledger"]


def test_correlate_labels_posted_spans_as_request() -> None:
    spans = [{"span_id": "a", "service_name": "web"}]
    assert client.post("/correlate", json={"service": "web", "spans": spans}).json()["telemetry_source"] == "request"


def test_correlate_never_uses_mock_when_it_is_not_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PERIMETER_ALLOW_MOCK", "false")
    body = client.post("/correlate", json={"service": "checkout-service"}).json()
    assert body["impacted_services"] == []
    assert body["telemetry_source"] == "live"


def test_draft_uses_ingested_telemetry_and_says_live() -> None:
    _ingest_live_trace()
    scripted = _draft_client("not json")
    try:
        body = client.post("/draft", json={"incident_id": "i", "service": "checkout-service"}).json()
    finally:
        app.dependency_overrides.clear()
    context = scripted.calls[0][1]
    assert body["telemetry_source"] == "live"
    assert "ledger" in context
    assert "log-bn-01" not in context and "met-bn-01" not in context


def test_draft_says_mock_when_the_store_is_empty() -> None:
    _draft_client(_good_draft)
    try:
        body = client.post("/draft", json={"incident_id": "inc-1", "service": "checkout-service"}).json()
    finally:
        app.dependency_overrides.clear()
    assert body["telemetry_source"] == "mock"


def test_draft_says_mock_when_posted_spans_are_topped_up_with_mock_logs() -> None:
    _draft_client(_good_draft)
    spans = [{"span_id": "a", "service_name": "checkout-service"}]
    try:
        body = client.post("/draft", json={"incident_id": "i", "service": "checkout-service", "spans": spans}).json()
    finally:
        app.dependency_overrides.clear()
    assert body["telemetry_source"] == "mock"


def test_draft_says_request_when_all_telemetry_was_posted() -> None:
    _draft_client(_good_draft)
    spans = [{"span_id": "a", "service_name": "checkout-service"}]
    try:
        body = client.post(
            "/draft", json={"incident_id": "i", "service": "checkout-service", "spans": spans, "logs": [], "metrics": []}
        ).json()
    finally:
        app.dependency_overrides.clear()
    assert body["telemetry_source"] == "request"


def test_draft_tags_live_events_with_incident_id(monkeypatch) -> None:
    from datetime import datetime, timezone
    from src.api import app
    from src.store import EventRecord, get_store, reset_store_cache

    reset_store_cache()
    monkeypatch.setenv("PERIMETER_EVENT_STORE", "memory")
    store = get_store()
    now = datetime.now(timezone.utc)
    store.insert_batch(
        [
            EventRecord(service="checkout-service", ts=now, event_type="span", span_id="s-1"),
            EventRecord(service="unrelated-service", ts=now, event_type="span", span_id="s-2"),
        ]
    )

    _draft_client(_good_draft)
    try:
        body = client.post(
            "/draft", json={"incident_id": "inc-live-99", "service": "checkout-service"}
        ).json()
    finally:
        app.dependency_overrides.clear()

    assert body["telemetry_source"] == "live"
    tagged = store.fetch_by_incident("inc-live-99")
    assert [e.service for e in tagged] == ["checkout-service"]
    reset_store_cache()
