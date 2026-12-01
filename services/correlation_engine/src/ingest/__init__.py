"""OTLP/HTTP JSON telemetry ingestion package."""

from .otlp import parse_otlp_logs, parse_otlp_traces
from .routes import router

__all__ = ["parse_otlp_logs", "parse_otlp_traces", "router"]
