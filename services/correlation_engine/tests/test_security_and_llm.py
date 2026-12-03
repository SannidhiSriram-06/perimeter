"""Engine bearer token, the mock-data default and the self-hosted model client."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from src.api import app, llm_client
from src.llm import GroqClient, LLMError, OpenAICompatibleClient
from src.store import reset_store_cache

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch):
    for name in (
        "PERIMETER_EVENT_STORE",
        "PERIMETER_ALLOW_MOCK",
        "PERIMETER_ENGINE_TOKEN",
        "PERIMETER_LLM_BASE_URL",
        "PERIMETER_LLM_API_KEY",
        "PERIMETER_LLM_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    reset_store_cache()
    yield
    reset_store_cache()


def test_mock_data_is_off_unless_asked_for() -> None:
    body = client.post("/correlate", json={"service": "checkout-service"}).json()
    assert body["impacted_services"] == []
    assert body["telemetry_source"] == "live"


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/correlate", {"service": "a"}),
        ("/draft", {"incident_id": "i", "service": "a"}),
        ("/route", {"alert_service_id": "a"}),
        ("/v1/traces", {"resourceSpans": []}),
        ("/v1/logs", {"resourceLogs": []}),
    ],
)
def test_token_is_required_when_configured(monkeypatch: pytest.MonkeyPatch, path: str, payload: dict) -> None:
    monkeypatch.setenv("PERIMETER_ENGINE_TOKEN", "s3cret-token")
    assert client.post(path, json=payload).status_code == 401
    assert client.post(path, json=payload, headers={"authorization": "Bearer wrong"}).status_code == 401


def test_right_token_is_accepted_and_health_stays_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PERIMETER_ENGINE_TOKEN", "s3cret-token")
    headers = {"authorization": "Bearer s3cret-token"}
    assert client.post("/correlate", json={"service": "a"}, headers=headers).status_code == 200
    assert client.get("/health").status_code == 200


# --- self-hosted model ---------------------------------------------------------------------------------


@pytest.fixture
def model_server():
    """A local OpenAI-compatible endpoint that records requests and answers with `reply`."""
    state = {"requests": [], "reply": (200, {"choices": [{"finish_reason": "stop", "message": {"content": '{"a": 1}'}}]})}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            state["requests"].append((self.path, self.headers.get("authorization"), body))
            status, payload = state["reply"]
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}/v1"
    yield state
    server.shutdown()


def test_self_hosted_client_calls_the_configured_endpoint(model_server) -> None:
    out = OpenAICompatibleClient(model_server["url"] + "/", model="llama3", api_key="k").complete("sys", "usr")
    assert out == '{"a": 1}'
    path, auth, body = model_server["requests"][0]
    assert (path, auth, body["model"], body["temperature"]) == ("/v1/chat/completions", "Bearer k", "llama3", 0)
    assert [m["content"] for m in body["messages"]] == ["sys", "usr"]
    assert body["response_format"]["type"] == "json_schema"


@pytest.mark.parametrize(
    "reply",
    [
        (500, {"error": "boom"}),
        (200, {"choices": []}),
        (200, {"choices": [{"finish_reason": "length", "message": {"content": "{"}}]}),
        (200, {"choices": [{"finish_reason": "stop", "message": {"content": ""}}]}),
    ],
)
def test_self_hosted_client_reports_failures_as_llm_error(model_server, reply) -> None:
    model_server["reply"] = reply
    with pytest.raises(LLMError):
        OpenAICompatibleClient(model_server["url"], model="llama3").complete("sys", "usr")


def test_self_hosted_client_rejects_non_http_urls() -> None:
    with pytest.raises(ValueError, match="http"):
        OpenAICompatibleClient("file:///etc/passwd", model="m")


def test_base_url_selects_the_self_hosted_model(monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(llm_client(), GroqClient)
    monkeypatch.setenv("PERIMETER_LLM_BASE_URL", "http://localhost:11434/v1")
    assert isinstance(llm_client(), OpenAICompatibleClient)
