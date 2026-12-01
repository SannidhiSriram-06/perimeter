"""FastAPI routes for OTLP/HTTP JSON trace and log ingestion."""

import json
from typing import Annotated, Any, Callable, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from ..store.base import EventRecord, EventStore
from ..store.in_memory import InMemoryEventStore
from .otlp import parse_otlp_logs, parse_otlp_traces

MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_RECORDS_PER_REQUEST = 5_000

router = APIRouter()
_fallback_store = InMemoryEventStore()


def get_ingest_store() -> EventStore:
    """Return the active EventStore instance for ingest routes."""
    return _fallback_store


def _read_json_body_sync_checks(content_length: str | None) -> None:
    if content_length is None:
        return
    try:
        declared = int(content_length)
    except ValueError as err:
        raise HTTPException(status_code=400, detail="Invalid Content-Length header") from err
    if declared > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Request payload exceeds size limit")


async def _parse_ingest_request(
    request: Request,
    parser: Callable[[Any], List[EventRecord]],
) -> List[EventRecord]:
    _read_json_body_sync_checks(request.headers.get("content-length"))
    raw_body = await request.body()
    if len(raw_body) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Request payload exceeds size limit")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise HTTPException(status_code=400, detail="Invalid JSON body") from err

    try:
        records = parser(payload)
    except (ValueError, TypeError, ValidationError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    if len(records) > MAX_RECORDS_PER_REQUEST:
        raise HTTPException(status_code=413, detail="Too many records in ingest payload")

    return records


@router.post("/v1/traces")
async def ingest_traces(
    request: Request,
    store: Annotated[EventStore, Depends(get_ingest_store)],
) -> Dict[str, int]:
    """Ingest OTLP/HTTP JSON trace spans into the event store."""
    records = await _parse_ingest_request(request, parse_otlp_traces)
    accepted = store.insert_batch(records)
    return {"accepted": accepted}


@router.post("/v1/logs")
async def ingest_logs(
    request: Request,
    store: Annotated[EventStore, Depends(get_ingest_store)],
) -> Dict[str, int]:
    """Ingest OTLP/HTTP JSON log records into the event store."""
    records = await _parse_ingest_request(request, parse_otlp_logs)
    accepted = store.insert_batch(records)
    return {"accepted": accepted}
