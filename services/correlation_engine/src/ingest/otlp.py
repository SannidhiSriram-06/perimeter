"""Parsers for OTLP/HTTP JSON trace and log payloads into EventRecord objects."""

from datetime import datetime, timezone
from typing import Any, Mapping

from ..store.base import EventRecord


def _extract_any_value(raw: Any) -> Any:
    """Decode an OTLP AnyValue dict into a plain Python value."""
    if not isinstance(raw, Mapping):
        return raw
    if "stringValue" in raw:
        return str(raw["stringValue"])
    if "intValue" in raw:
        try:
            return int(raw["intValue"])
        except (TypeError, ValueError) as err:
            raise ValueError(f"invalid intValue: {raw['intValue']!r}") from err
    if "doubleValue" in raw:
        try:
            return float(raw["doubleValue"])
        except (TypeError, ValueError) as err:
            raise ValueError(f"invalid doubleValue: {raw['doubleValue']!r}") from err
    if "boolValue" in raw:
        return bool(raw["boolValue"])
    if "arrayValue" in raw:
        values = raw["arrayValue"].get("values", [])
        return [_extract_any_value(v) for v in values]
    if "kvlistValue" in raw:
        return _parse_attributes(raw["kvlistValue"].get("values", []))
    return dict(raw)


def _parse_attributes(raw_attrs: Any) -> dict[str, Any]:
    """Convert OTLP KeyValue list into a flat dictionary."""
    if raw_attrs is None:
        return {}
    if not isinstance(raw_attrs, list):
        raise ValueError("attributes must be a list")
    parsed: dict[str, Any] = {}
    for entry in raw_attrs:
        if not isinstance(entry, Mapping) or "key" not in entry:
            raise ValueError("attribute entry must be an object with 'key'")
        key = str(entry["key"])
        parsed[key] = _extract_any_value(entry.get("value"))
    return parsed


def _extract_service_name(resource_block: Mapping[str, Any]) -> str:
    """Extract required non-empty `service.name` from a resource object."""
    resource = resource_block.get("resource")
    if not isinstance(resource, Mapping):
        raise ValueError("resource entry must contain a 'resource' object")
    attrs = _parse_attributes(resource.get("attributes", []))
    service_name = attrs.get("service.name")
    if not isinstance(service_name, str) or not service_name.strip():
        raise ValueError("resource attributes missing non-empty service.name")
    return service_name.strip()


def _parse_nano(value: Any, field_name: str) -> int | None:
    if value is None or value == "":
        return None
    try:
        nanos = int(value)
    except (TypeError, ValueError) as err:
        raise ValueError(f"invalid {field_name}: {value!r}") from err
    if nanos < 0:
        raise ValueError(f"{field_name} must be non-negative")
    return nanos


def _ns_to_datetime(nanos: int | None) -> datetime:
    if nanos is None:
        return datetime.now(timezone.utc)
    return datetime.fromtimestamp(nanos / 1_000_000_000, tz=timezone.utc)


def _http_status(attrs: Mapping[str, Any]) -> int | None:
    raw = attrs.get("http.status_code")
    if raw is None:
        raw = attrs.get("http.response.status_code")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError) as err:
        raise ValueError(f"invalid HTTP status attribute: {raw!r}") from err


def _is_error_status(status: Any, http_code: int | None) -> bool:
    if http_code is not None and http_code >= 500:
        return True
    if isinstance(status, Mapping):
        code = status.get("code")
        if code in (2, "STATUS_CODE_ERROR", "ERROR"):
            return True
    return False


def _severity_from_number(severity_number: Any) -> str | None:
    if not isinstance(severity_number, int):
        return None
    if severity_number >= 21:
        return "FATAL"
    if severity_number >= 17:
        return "ERROR"
    if severity_number >= 13:
        return "WARN"
    if severity_number >= 9:
        return "INFO"
    if severity_number >= 5:
        return "DEBUG"
    if severity_number >= 1:
        return "TRACE"
    return None


def parse_otlp_traces(payload: Any) -> list[EventRecord]:
    """Parse an OTLP/HTTP JSON ExportTraceServiceRequest into EventRecord items."""
    if not isinstance(payload, Mapping):
        raise ValueError("trace payload must be a JSON object")
    resource_spans = payload.get("resourceSpans")
    if not isinstance(resource_spans, list):
        raise ValueError("trace payload must contain a 'resourceSpans' list")

    records: list[EventRecord] = []
    for res_entry in resource_spans:
        if not isinstance(res_entry, Mapping):
            raise ValueError("resourceSpans entries must be objects")
        service = _extract_service_name(res_entry)
        scope_spans = res_entry.get("scopeSpans", [])
        if not isinstance(scope_spans, list):
            raise ValueError("scopeSpans must be a list")

        for scope_entry in scope_spans:
            if not isinstance(scope_entry, Mapping):
                raise ValueError("scopeSpans entries must be objects")
            spans = scope_entry.get("spans", [])
            if not isinstance(spans, list):
                raise ValueError("spans must be a list")

            for span in spans:
                if not isinstance(span, Mapping):
                    raise ValueError("span entries must be objects")
                attrs = _parse_attributes(span.get("attributes", []))
                start_ns = _parse_nano(span.get("startTimeUnixNano"), "startTimeUnixNano")
                end_ns = _parse_nano(span.get("endTimeUnixNano"), "endTimeUnixNano")

                duration_ms: float | None = None
                if start_ns is not None and end_ns is not None:
                    duration_ms = max(0.0, (end_ns - start_ns) / 1_000_000.0)

                status_obj = span.get("status")
                status_message = (
                    str(status_obj["message"])
                    if isinstance(status_obj, Mapping) and status_obj.get("message")
                    else None
                )
                http_code = _http_status(attrs)
                severity = "ERROR" if _is_error_status(status_obj, http_code) else None

                span_payload: dict[str, Any] = {}
                if span.get("name"):
                    span_payload["name"] = str(span["name"])
                if status_message:
                    span_payload["status_message"] = status_message
                if attrs:
                    span_payload["attributes"] = attrs

                records.append(
                    EventRecord(
                        service=service,
                        ts=_ns_to_datetime(start_ns if start_ns is not None else end_ns),
                        event_type="span",
                        trace_id=span.get("traceId") or None,
                        span_id=span.get("spanId") or None,
                        parent_span_id=span.get("parentSpanId") or None,
                        status_code=http_code,
                        duration_ms=duration_ms,
                        severity=severity,
                        payload=span_payload,
                    )
                )
    return records


def parse_otlp_logs(payload: Any) -> list[EventRecord]:
    """Parse an OTLP/HTTP JSON ExportLogsServiceRequest into EventRecord items."""
    if not isinstance(payload, Mapping):
        raise ValueError("logs payload must be a JSON object")
    resource_logs = payload.get("resourceLogs")
    if not isinstance(resource_logs, list):
        raise ValueError("logs payload must contain a 'resourceLogs' list")

    records: list[EventRecord] = []
    for res_entry in resource_logs:
        if not isinstance(res_entry, Mapping):
            raise ValueError("resourceLogs entries must be objects")
        service = _extract_service_name(res_entry)
        scope_logs = res_entry.get("scopeLogs", [])
        if not isinstance(scope_logs, list):
            raise ValueError("scopeLogs must be a list")

        for scope_entry in scope_logs:
            if not isinstance(scope_entry, Mapping):
                raise ValueError("scopeLogs entries must be objects")
            log_records = scope_entry.get("logRecords", [])
            if not isinstance(log_records, list):
                raise ValueError("logRecords must be a list")

            for record in log_records:
                if not isinstance(record, Mapping):
                    raise ValueError("logRecords entries must be objects")
                attrs = _parse_attributes(record.get("attributes", []))
                time_ns = _parse_nano(record.get("timeUnixNano"), "timeUnixNano")
                if time_ns is None:
                    time_ns = _parse_nano(
                        record.get("observedTimeUnixNano"),
                        "observedTimeUnixNano",
                    )

                body_val = _extract_any_value(record.get("body"))
                message = "" if body_val is None else str(body_val)

                severity_text = record.get("severityText")
                severity = (
                    str(severity_text).strip().upper()
                    if isinstance(severity_text, str) and severity_text.strip()
                    else _severity_from_number(record.get("severityNumber"))
                )

                log_payload: dict[str, Any] = {"message": message}
                if attrs:
                    log_payload["attributes"] = attrs

                records.append(
                    EventRecord(
                        service=service,
                        ts=_ns_to_datetime(time_ns),
                        event_type="log",
                        trace_id=record.get("traceId") or None,
                        span_id=record.get("spanId") or None,
                        severity=severity,
                        payload=log_payload,
                    )
                )
    return records
