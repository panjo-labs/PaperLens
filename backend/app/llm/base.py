"""The language-model abstraction. The rest of the application depends on THIS, never on a vendor.

A provider takes a system prompt and a user prompt and returns the model's text. Parsing that text and
checking it against the evidence rules is the caller's job (see app/services/evidence/llm_extractor.py),
because only the caller knows what a correct answer looks like.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Literal, Protocol

LLMErrorKind = Literal["timeout", "rate_limited", "unavailable", "auth", "bad_request", "bad_response"]


class LLMError(Exception):
    """A language-model call failed in an expected way. `message` is safe to show to API clients
    (it never contains the URL, the API key, the prompt, or the model's raw answer)."""

    def __init__(self, kind: LLMErrorKind, message: str) -> None:
        super().__init__(f"llm: {message}")
        self.kind: LLMErrorKind = kind
        self.message = message


@dataclass(frozen=True)
class LLMResponse:
    text: str  # the model's answer (expected to be a JSON document)
    model: str  # the model that answered, as reported by the provider (or the configured one)
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMProvider(Protocol):
    """Anything that can answer a prompt with JSON text. Today: `OpenWeightLLMProvider`."""

    name: str  # e.g. "llm"
    model: str  # the configured model id, recorded in evidence for traceability

    async def generate(self, *, system: str, user: str, schema: dict[str, Any] | None = None) -> LLMResponse:
        """Raise LLMError on any failure (timeout, rate limit, unavailable, bad answer). Never return partial text."""
        ...


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


def parse_json_object(text: str) -> dict[str, Any]:
    """Parse a model answer into a JSON object, or raise LLMError("bad_response").

    Models sometimes wrap JSON in a markdown code fence, so that one harmless habit is tolerated.
    Anything else that is not exactly one JSON object (prose around it, a list, a number) is rejected.
    """
    candidate = text.strip()
    fenced = _FENCE.match(candidate)
    if fenced:
        candidate = fenced.group(1)
    try:
        data = json.loads(candidate)
    except (ValueError, RecursionError):
        raise LLMError("bad_response", "the model's answer was not valid JSON") from None
    if not isinstance(data, dict):
        raise LLMError("bad_response", "the model's answer was not a JSON object")
    return data
