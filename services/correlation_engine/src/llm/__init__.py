"""LLM draft contract, prompt, client and the fact-checking validator."""

from .client import DEFAULT_MODEL, GroqClient, LLMClient, LLMError, OpenAICompatibleClient, ScriptedClient
from .draft import DraftOutcome, generate_draft
from .prompt import SYSTEM_PROMPT, build_prompt
from .schema import Draft
from .validator import ClaimResult, DraftIssue, DraftRejected, ValidationResult, render_claim_text, validate_draft

__all__ = [
    "GroqClient",
    "ClaimResult",
    "DEFAULT_MODEL",
    "Draft",
    "DraftIssue",
    "DraftOutcome",
    "DraftRejected",
    "LLMClient",
    "LLMError",
    "OpenAICompatibleClient",
    "SYSTEM_PROMPT",
    "ScriptedClient",
    "ValidationResult",
    "build_prompt",
    "render_claim_text",
    "generate_draft",
    "validate_draft",
]
