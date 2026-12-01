"""Unit tests for evaluation/measure_e2e.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def test_compute_e2e_seconds_from_iso_timestamps() -> None:
    from evaluation.measure_e2e import compute_e2e_seconds

    elapsed = compute_e2e_seconds(
        fired_at="2026-12-01T10:00:00Z",
        drafted_at="2026-12-01T10:00:04.500Z",
    )
    assert elapsed == pytest.approx(4.5)


def test_compute_e2e_seconds_raises_on_negative_duration() -> None:
    from evaluation.measure_e2e import compute_e2e_seconds

    with pytest.raises(ValueError, match="Negative e2e duration"):
        compute_e2e_seconds(
            fired_at="2026-12-01T10:00:05Z",
            drafted_at="2026-12-01T10:00:01Z",
        )


def test_fetch_incident_timing_polls_and_scores_stored_json_draft() -> None:
    from evaluation.measure_e2e import fetch_incident_timing

    stored_payload = json.dumps(
        {
            "status": "ok",
            "draft": {
                "hypothesis": {
                    "root_cause_service": "payment-gateway",
                    "cascade_path": ["payment-gateway", "checkout-service"],
                    "summary": "Payment gateway crashed.",
                    "confidence": "high",
                }
            },
            "validation": {
                "ok": True,
                "claims": [
                    {"id": "c1", "supported": True, "reasons": [], "rendered_text": "edge"}
                ],
            },
        }
    )

    first_resp = MagicMock()
    first_resp.read.return_value = json.dumps(
        {
            "incident": {
                "id": "inc-123",
                "created_at": "2026-12-01T10:00:00.200Z",
                "drafted_at": None,
                "root_cause_draft": None,
            }
        }
    ).encode("utf-8")
    first_resp.__enter__ = lambda s: s
    first_resp.__exit__ = lambda *args: None

    second_resp = MagicMock()
    second_resp.read.return_value = json.dumps(
        {
            "incident": {
                "id": "inc-123",
                "created_at": "2026-12-01T10:00:00.200Z",
                "drafted_at": "2026-12-01T10:00:03.250Z",
                "root_cause_draft": stored_payload,
            }
        }
    ).encode("utf-8")
    second_resp.__enter__ = lambda s: s
    second_resp.__exit__ = lambda *args: None

    with patch("urllib.request.urlopen", side_effect=[first_resp, second_resp]):
        result = fetch_incident_timing(
            bff_url="http://127.0.0.1:3001",
            incident_id="inc-123",
            token="test-jwt",
            timeout_seconds=5.0,
            poll_interval=0.0,
            fired_at="2026-12-01T10:00:00Z",
            target_service="payment-gateway",
        )

    assert result["incident_id"] == "inc-123"
    assert result["start_time_source"] == "fired_at_arg"
    assert result["e2e_seconds"] == pytest.approx(3.25)
    assert result["root_cause_draft"]["hypothesis"]["root_cause_service"] == "payment-gateway"
    assert result["validation"]["ok"] is True
    assert result["llm_score"]["root_cause_hit"] is True
    assert result["llm_score"]["verified_claims"] == 1


def test_validate_bff_target_rejects_untrusted_hosts_and_bad_ids() -> None:
    from evaluation.measure_e2e import validate_bff_target

    assert (
        validate_bff_target("http://127.0.0.1:3001/", "inc-123")
        == "http://127.0.0.1:3001/api/v1/incidents/inc-123"
    )
    with pytest.raises(ValueError, match="Unsupported BFF URL"):
        validate_bff_target("http://evil.example.com", "inc-123")
    with pytest.raises(ValueError, match="Invalid incident ID"):
        validate_bff_target("http://127.0.0.1:3001", "../admin")
