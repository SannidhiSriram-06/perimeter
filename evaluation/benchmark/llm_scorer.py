"""Scorer for AI root-cause drafts and claim verification results.

Compares the LLM draft's `hypothesis.root_cause_service` (defined in
`services/correlation_engine/src/llm/schema.py`) against the injected target service
and summarizes verified vs. flagged claims from the deterministic validator.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def score_root_cause(
    draft: Mapping[str, Any] | None,
    target_service: str,
) -> dict[str, Any]:
    """Compare the draft's `hypothesis.root_cause_service` with `target_service`."""
    expected = target_service.strip()
    if not draft or not isinstance(draft, Mapping):
        return {
            "root_cause_hit": False,
            "predicted_service": None,
            "expected_service": expected,
            "confidence": None,
        }

    hypothesis = draft.get("hypothesis")
    if not isinstance(hypothesis, Mapping):
        return {
            "root_cause_hit": False,
            "predicted_service": None,
            "expected_service": expected,
            "confidence": None,
        }

    raw_predicted = hypothesis.get("root_cause_service")
    predicted = str(raw_predicted).strip() if raw_predicted else None
    confidence = hypothesis.get("confidence")

    return {
        "root_cause_hit": bool(predicted and predicted == expected),
        "predicted_service": predicted,
        "expected_service": expected,
        "confidence": str(confidence) if confidence is not None else None,
    }


def score_claims(validation: Mapping[str, Any] | None) -> dict[str, Any]:
    """Count verified (supported) and flagged (unsupported) claims in a validation result."""
    if not validation or not isinstance(validation, Mapping):
        return {
            "total_claims": 0,
            "verified_claims": 0,
            "flagged_claims": 0,
            "verification_rate": 0.0,
            "validation_ok": False,
        }

    raw_claims = validation.get("claims")
    claims = raw_claims if isinstance(raw_claims, list) else []

    verified = sum(1 for c in claims if isinstance(c, Mapping) and c.get("supported") is True)
    total = len(claims)
    flagged = total - verified
    rate = round(verified / total, 4) if total > 0 else 0.0

    return {
        "total_claims": total,
        "verified_claims": verified,
        "flagged_claims": flagged,
        "verification_rate": rate,
        "validation_ok": bool(validation.get("ok", flagged == 0 and total > 0)),
    }


def score_llm_draft(
    draft: Mapping[str, Any] | None,
    validation: Mapping[str, Any] | None,
    target_service: str,
) -> dict[str, Any]:
    """Return combined root-cause accuracy and claim verification metrics for an LLM draft."""
    rc = score_root_cause(draft, target_service)
    claims = score_claims(validation)
    return {**rc, **claims}
