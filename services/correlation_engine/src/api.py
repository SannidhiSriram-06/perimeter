"""HTTP interface to the correlation engine, so the BFF can ask for a blast radius.

Run from the engine directory:
    uvicorn src.api:app --port 8000
"""

import dataclasses
import os
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .auth import require_engine_token
from .compressor import DEFAULT_TOKEN_BUDGET, compress
from .graph import BlastRadiusReport, Direction, ServiceDependencyGraph
from .ingest.routes import router as ingest_router
from .llm import GroqClient, LLMClient, OpenAICompatibleClient, generate_draft
from .mock.fixtures import get_sample_logs, get_sample_metrics, get_sample_trace_spans
from .router import Service, TeamMember, route_incident
from .store import Telemetry, get_store, load_telemetry

app = FastAPI(title="Perimeter correlation engine")
# OTLP/HTTP JSON receivers: POST /v1/traces and /v1/logs, fed by the OpenTelemetry Collector.
app.include_router(ingest_router, dependencies=[Depends(require_engine_token)])

# Telemetry lists are capped well below what the compressor could process in a few seconds, because authentication
# is optional (see src/auth.py). Extra keys are kept (OpenTelemetry spans carry many attributes).
MAX_ITEMS = 2_000


class Span(BaseModel):
    model_config = ConfigDict(extra="allow")
    span_id: Optional[str] = Field(default=None, max_length=200)
    parent_span_id: Optional[str] = Field(default=None, max_length=200)
    service_name: Optional[str] = Field(default=None, max_length=200)
    duration_ms: Optional[float] = Field(default=None, allow_inf_nan=False)
    status_code: Optional[int] = None
    status_message: Optional[str] = None


class LogLine(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = Field(default=None, max_length=200)
    service: Optional[str] = Field(default=None, max_length=200)
    level: Optional[str] = None
    timestamp: Optional[str] = None
    message: Optional[str] = None


class MetricSample(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = Field(default=None, max_length=200)
    service: Optional[str] = Field(default=None, max_length=200)
    name: Optional[str] = None
    value: Optional[float] = Field(default=None, allow_inf_nan=False)
    baseline: Optional[float] = Field(default=None, allow_inf_nan=False)
    timestamp: Optional[str] = None


def _plain(items: Optional[List[BaseModel]]) -> Optional[List[Dict[str, Any]]]:
    """Back to plain dicts with exactly the keys the caller sent, which is what the graph and compressor read."""
    return None if items is None else [i.model_dump(exclude_unset=True) for i in items]


class CorrelateRequest(BaseModel):
    service: str = Field(..., min_length=1, max_length=200, description="Service the alert fired on")
    max_depth: int = Field(default=3, ge=0, le=20)
    direction: Direction = "downstream"
    spans: Optional[List[Span]] = Field(
        default=None, max_length=MAX_ITEMS, description="OpenTelemetry spans to build the graph from"
    )


def _mock_allowed() -> bool:
    return os.getenv("PERIMETER_ALLOW_MOCK", "false").strip().lower() == "true"


def _gather_telemetry(
    spans: Optional[List[Dict[str, Any]]],
    logs: Optional[List[Dict[str, Any]]],
    metrics: Optional[List[Dict[str, Any]]],
    fired_at: Optional[str] = None,
) -> Tuple[Telemetry, str]:
    """Fill whatever the request did not send, and say where the data came from.

    Missing lists come from the event store. When the store has no spans, the mock fixtures stand in only if
    PERIMETER_ALLOW_MOCK is true. The source is "mock" if any mock data was used, else "request" if the caller
    sent the spans, else "live".
    """
    if spans is not None and logs is not None and metrics is not None:
        return Telemetry(spans, logs, metrics), "request"
    fallback = load_telemetry(get_store())
    source = "live" if spans is None else "request"
    if not fallback.spans and _mock_allowed():
        fallback = Telemetry(get_sample_trace_spans(), get_sample_logs(fired_at), get_sample_metrics(fired_at))
        source = "mock"
    filled = Telemetry(
        fallback.spans if spans is None else spans,
        fallback.logs if logs is None else logs,
        fallback.metrics if metrics is None else metrics,
    )
    return filled, source


class CorrelateResponse(BlastRadiusReport):
    telemetry_source: Literal["request", "live", "mock"]


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.post("/correlate", dependencies=[Depends(require_engine_token)])
def correlate(request: CorrelateRequest) -> CorrelateResponse:
    # Only spans matter here, so logs and metrics are passed as empty rather than loaded.
    telemetry, source = _gather_telemetry(_plain(request.spans), [], [])
    graph = ServiceDependencyGraph()
    graph.load_spans(telemetry.spans)
    report = graph.get_blast_radius_report(request.service, request.max_depth, request.direction)
    return CorrelateResponse(**report.model_dump(), telemetry_source=source)


class DraftRequest(CorrelateRequest):
    incident_id: str = Field(..., min_length=1, max_length=100)
    alertname: str = Field(default="alert", max_length=100)
    fired_at: Optional[str] = Field(default=None, max_length=40)
    direction: Direction = "both"
    logs: Optional[List[LogLine]] = Field(default=None, max_length=MAX_ITEMS, description="Log lines (id, service, level, timestamp, message)")
    metrics: Optional[List[MetricSample]] = Field(default=None, max_length=MAX_ITEMS, description="Metric samples (id, service, name, value, baseline, timestamp)")
    token_budget: int = Field(default=DEFAULT_TOKEN_BUDGET, ge=500, le=20_000, description="Estimated tokens (characters / 4) for the context")


def llm_client() -> LLMClient:
    base_url = os.getenv("PERIMETER_LLM_BASE_URL", "").strip()
    return OpenAICompatibleClient(base_url) if base_url else GroqClient()


@app.post("/draft", dependencies=[Depends(require_engine_token)], responses={422: {"description": "token_budget is too small for the blast radius and trace edges"}})
def draft(request: DraftRequest, client: Annotated[LLMClient, Depends(llm_client)]) -> Dict[str, Any]:
    """Correlate, build the context, ask the model once and fact-check the answer.

    `status` is ok, flagged, rejected or llm_error (see src/llm/draft.py). `draft` is set for ok and flagged only.
    `telemetry_source` is request, live or mock.
    """
    (spans, logs, metrics), source = _gather_telemetry(
        _plain(request.spans), _plain(request.logs), _plain(request.metrics), request.fired_at
    )
    graph = ServiceDependencyGraph()
    graph.load_spans(spans)
    report = graph.get_blast_radius_report(request.service, request.max_depth, request.direction)
    alert = {"alertname": request.alertname, "service": request.service, "fired_at": request.fired_at}
    try:
        context = compress(
            request.incident_id, alert, graph, report.impacted_services, spans, logs, metrics, request.token_budget
        )
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    if source == "live" and report.impacted_services:
        get_store().tag_incident(request.incident_id, report.impacted_services)
    outcome = generate_draft(context, client, known_services=graph.graph.nodes)
    return {
        "status": outcome.status,
        "draft": outcome.draft,
        "validation": dataclasses.asdict(outcome.validation) if outcome.validation else None,
        "error": outcome.error,
        "telemetry_source": source,
    }


class ServiceItem(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str = Field(..., min_length=1, max_length=100)
    name: str = Field(..., min_length=1, max_length=100)
    owning_team_id: str = Field(..., min_length=1, max_length=100)
    tier: str = Field(default="medium", max_length=50)
    skills: Optional[List[str]] = Field(default=None, max_length=50)


class TeamMemberItem(BaseModel):
    model_config = ConfigDict(extra="allow")
    user_id: str = Field(..., min_length=1, max_length=50)
    team_id: str = Field(..., min_length=1, max_length=100)
    name: str = Field(default="", max_length=100)
    seniority: str = Field(default="mid", max_length=20)
    skills: Optional[List[str]] = Field(default=None, max_length=50)
    telegram_chat_id: Optional[str] = Field(default=None, max_length=100)
    is_on_leave: bool = False
    on_call_status: bool = False


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    alert_service_id: str = Field(..., min_length=1, max_length=100, description="Service the alert fired on")
    blast_radius: Optional[List[str]] = Field(
        default=None, max_length=MAX_ITEMS, description="Services in the blast radius"
    )
    root_cause_service: Optional[str] = Field(default=None, max_length=100)
    required_skills: Optional[List[str]] = Field(default=None, max_length=50)
    incident_id: Optional[str] = Field(default=None, max_length=100)
    services: Optional[List[ServiceItem]] = Field(
        default=None, max_length=MAX_ITEMS, description="Optional custom service directory"
    )
    members: Optional[List[TeamMemberItem]] = Field(
        default=None, max_length=MAX_ITEMS, description="Optional custom team directory"
    )
    admin_user_id: Optional[str] = Field(default=None, min_length=1, max_length=50)
    admin_name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    admin_telegram_chat_id: Optional[str] = Field(default=None, max_length=100)


@app.post("/route", dependencies=[Depends(require_engine_token)])
def route(request: RouteRequest) -> Dict[str, Any]:
    """Scores candidate responders and assigns optimal primary and secondary responders."""
    custom_services = None
    if request.services is not None:
        custom_services = [
            Service(
                id=s.id,
                name=s.name,
                owning_team_id=s.owning_team_id,
                tier=s.tier,
                skills=s.skills or [],
            )
            for s in request.services
        ]

    custom_members = None
    if request.members is not None:
        custom_members = [
            TeamMember(
                user_id=m.user_id,
                team_id=m.team_id,
                name=m.name,
                seniority=m.seniority if m.seniority in ("junior", "mid", "senior", "lead") else "mid",
                skills=m.skills or [],
                telegram_chat_id=m.telegram_chat_id,
                is_on_leave=m.is_on_leave,
                on_call_status=m.on_call_status,
            )
            for m in request.members
        ]

    admin_kwargs: Dict[str, Any] = {}
    if request.admin_user_id is not None:
        admin_kwargs["admin_user_id"] = request.admin_user_id
    if request.admin_name is not None:
        admin_kwargs["admin_name"] = request.admin_name
    if request.admin_telegram_chat_id is not None:
        admin_kwargs["admin_telegram_chat_id"] = request.admin_telegram_chat_id

    report = route_incident(
        alert_service_id=request.alert_service_id,
        blast_radius=request.blast_radius or [],
        root_cause_service=request.root_cause_service,
        required_skills=request.required_skills,
        services=custom_services,
        members=custom_members,
        incident_id=request.incident_id,
        **admin_kwargs,
    )

    return dataclasses.asdict(report)

