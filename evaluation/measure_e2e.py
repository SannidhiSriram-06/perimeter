"""Measure end-to-end pipeline latency from alert fire time to `drafted_at` via the BFF."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.request
from datetime import datetime, timezone
from typing import Any

try:
    from datetime import UTC
except ImportError:  # pragma: no cover
    UTC = timezone.utc  # noqa: UP017

SAFE_INCIDENT_ID_REGEX = re.compile(r"^[a-zA-Z0-9-]+$")
ALLOWED_BFF_URLS: dict[str, str] = {
    "http://127.0.0.1:3001": "http://127.0.0.1:3001",
    "http://localhost:3001": "http://localhost:3001",
    "http://perimeter-bff.perimeter.svc.cluster.local:3001": (
        "http://perimeter-bff.perimeter.svc.cluster.local:3001"
    ),
}


def validate_bff_target(bff_url: str, incident_id: str) -> str:
    """Validate BFF base URL and incident ID against allowlists to prevent SSRF."""
    base = ALLOWED_BFF_URLS.get(bff_url.strip().rstrip("/"))
    if not base:
        raise ValueError(
            f"Unsupported BFF URL '{bff_url}'. Allowed: {', '.join(sorted(ALLOWED_BFF_URLS))}"
        )
    cleaned_id = incident_id.strip()
    if not SAFE_INCIDENT_ID_REGEX.match(cleaned_id):
        raise ValueError(f"Invalid incident ID '{incident_id}'.")
    return f"{base}/api/v1/incidents/{cleaned_id}"


def parse_iso_timestamp(value: str) -> datetime:
    """Parse an ISO-8601 timestamp string (supporting trailing 'Z') into UTC datetime."""
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def compute_e2e_seconds(fired_at: str, drafted_at: str) -> float:
    """Compute elapsed seconds between alert fire timestamp and draft completion timestamp."""
    start = parse_iso_timestamp(fired_at)
    end = parse_iso_timestamp(drafted_at)
    delta = (end - start).total_seconds()
    if delta < 0:
        raise ValueError(
            f"Negative e2e duration ({delta}s): drafted_at ({drafted_at}) is before "
            f"fired_at ({fired_at})."
        )
    return round(delta, 4)


def _unwrap_stored_draft(
    raw_draft: Any,
    fallback_validation: Any = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Parse BFF-stored `root_cause_draft` (TEXT JSON string or dict) into (draft, validation)."""
    if raw_draft is None:
        return None, fallback_validation if isinstance(fallback_validation, dict) else None

    parsed = json.loads(raw_draft) if isinstance(raw_draft, str) else raw_draft
    if not isinstance(parsed, dict):
        return None, fallback_validation if isinstance(fallback_validation, dict) else None

    if "draft" in parsed or "validation" in parsed:
        draft = parsed.get("draft")
        validation = parsed.get("validation")
        return (
            draft if isinstance(draft, dict) else None,
            validation
            if isinstance(validation, dict)
            else (fallback_validation if isinstance(fallback_validation, dict) else None),
        )

    return parsed, fallback_validation if isinstance(fallback_validation, dict) else None


def fetch_incident_timing(
    bff_url: str,
    incident_id: str,
    token: str,
    timeout_seconds: float = 60.0,
    poll_interval: float = 1.0,
    fired_at: str | None = None,
    target_service: str | None = None,
) -> dict[str, Any]:
    """Poll `GET /api/v1/incidents/:id` until `drafted_at` is set and return timing metrics."""
    url = validate_bff_target(bff_url, incident_id)
    deadline = time.monotonic() + timeout_seconds

    while True:
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=10.0) as resp:  # nosec B310
            payload = json.loads(resp.read().decode("utf-8"))

        incident = payload.get("incident") if isinstance(payload, dict) else None
        if not isinstance(incident, dict):
            raise TypeError(f"Unexpected BFF response for incident {incident_id}: {payload}")

        drafted_at = incident.get("drafted_at")
        if fired_at:
            start_ts = fired_at
            start_time_source = "fired_at_arg"
        elif incident.get("fired_at"):
            start_ts = incident["fired_at"]
            start_time_source = "incident.fired_at"
        else:
            start_ts = incident.get("created_at")
            start_time_source = "incident.created_at"

        if drafted_at and start_ts:
            draft, validation = _unwrap_stored_draft(
                incident.get("root_cause_draft"),
                incident.get("validation"),
            )
            result: dict[str, Any] = {
                "incident_id": incident_id,
                "fired_at": start_ts,
                "start_time_source": start_time_source,
                "drafted_at": drafted_at,
                "e2e_seconds": compute_e2e_seconds(start_ts, drafted_at),
                "root_cause_draft": draft,
                "validation": validation,
            }
            if target_service:
                from evaluation.benchmark.llm_scorer import score_llm_draft

                result["llm_score"] = score_llm_draft(draft, validation, target_service)
            return result

        if time.monotonic() >= deadline:
            raise TimeoutError(
                f"Timed out after {timeout_seconds}s waiting for drafted_at on {incident_id}"
            )
        time.sleep(poll_interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure BFF alert-to-draft latency.")
    parser.add_argument("--bff-url", default=os.getenv("BFF_URL", "http://127.0.0.1:3001"))
    parser.add_argument("--incident-id", required=True, help="Incident UUID to measure")
    parser.add_argument("--token", default=os.getenv("BFF_TOKEN", ""), help="Admin JWT token")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--fired-at", default=None, help="ISO-8601 alert fire timestamp")
    parser.add_argument(
        "--target-service",
        default=None,
        help="Optional target service to score root_cause_draft via llm_scorer",
    )
    args = parser.parse_args()

    result = fetch_incident_timing(
        bff_url=args.bff_url,
        incident_id=args.incident_id,
        token=args.token,
        timeout_seconds=args.timeout,
        fired_at=args.fired_at,
        target_service=args.target_service,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
