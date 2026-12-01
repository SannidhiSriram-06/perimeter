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
