"""The language-model abstraction. The rest of the application depends on THIS, never on a vendor.

A provider takes a system prompt and a user prompt and returns the model's text. Parsing that text and
checking it against the evidence rules is the caller's job (see app/services/evidence/llm_extractor.py),
because only the caller knows what a correct answer looks like.
"""

import json
import logging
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


async def generate_json(provider: "LLMProvider", *, system: str, user: str, schema: dict[str, Any] | None = None,
                        retries: int = 1) -> tuple[dict[str, Any], "LLMResponse"]:
    """Ask the model and parse its JSON object, asking again (up to `retries` times) when the reply is unusable.

    Live runs showed the same request giving an unusable reply once and a good one when repeated (output varies even at
    temperature 0). Only "bad_response" is retried: a timeout or rate limit would only get worse with another request.
    """
    for attempt in range(retries + 1):
        response = await provider.generate(system=system, user=user, schema=schema)
        try:
            return parse_json_object(response.text), response
        except LLMError:
            if attempt == retries:
                raise
            logging.getLogger(__name__).warning("unusable model reply; asking once more")
    raise AssertionError("unreachable")


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


def parse_json_object(text: str) -> dict[str, Any]:
    """Parse a model answer into a JSON object, or raise LLMError("bad_response").

    Two harmless habits are tolerated: a markdown code fence around the JSON, and the object wrapped in a list together
    with nothing but blank padding (`[{...}, ""]`, seen from gpt-oss in a live run). Anything else that is not exactly one
    JSON object (prose around it, several objects, a number) is rejected.
    """
    candidate = text.strip()
    fenced = _FENCE.match(candidate)
    if fenced:
        candidate = fenced.group(1)
    try:
        data = json.loads(candidate)
    except (ValueError, RecursionError):
        raise LLMError("bad_response", "the model's answer was not valid JSON") from None
    if isinstance(data, list):
        objects = [item for item in data if isinstance(item, dict)]
        padding = [item for item in data if not isinstance(item, dict)]
        if len(objects) == 1 and all(item in ("", None) for item in padding):
            data = objects[0]
    if not isinstance(data, dict):
        raise LLMError("bad_response", "the model's answer was not a JSON object")
    return data
