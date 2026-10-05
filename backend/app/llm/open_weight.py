"""OpenWeightLLMProvider: talks to an open-weight model over an OpenAI-compatible chat-completions API.

"OpenAI-compatible" is only the wire format (a de facto standard that many hosts and local servers speak:
Groq, Together, Fireworks, Hugging Face, vLLM, Ollama...). The MODEL is open-weight; swapping host or model is
a settings change (LLM_BASE_URL / LLM_MODEL), not a code change. Everything vendor-specific lives in this file.

Request:  POST {base_url}/chat/completions
          {"model": ..., "messages": [system, user], "temperature": 0, "max_tokens": N,
           "response_format": {...}, "reasoning_effort": ...}      (the last two only when configured)
Response: {"choices": [{"message": {"content": "<json text>"}, "finish_reason": "stop"}], "usage": {...}}
"""

from typing import Any

import httpx

from app.config import Settings
from app.llm.base import LLMError, LLMResponse
from app.providers.base import ProviderError
from app.providers.http import ProviderHttp
from app.providers.rate_limit import RateLimiter


class OpenWeightLLMProvider:
    name = "llm"

    def __init__(self, client: httpx.AsyncClient, settings: Settings, rate_limiter: RateLimiter | None = None) -> None:
        if not (settings.llm_base_url and settings.llm_model):
            raise ValueError("LLM_BASE_URL and LLM_MODEL must be set to use the language model")
        self.model = settings.llm_model
        self._url = f"{settings.llm_base_url}/chat/completions"
        self._max_tokens = settings.llm_max_output_tokens
        self._response_format = settings.llm_response_format
        self._reasoning_effort = settings.llm_reasoning_effort
        self._headers = {"Content-Type": "application/json"}
        if settings.llm_api_key:
            self._headers["Authorization"] = f"Bearer {settings.llm_api_key.get_secret_value()}"
        # Shared retry/timeout behaviour; only the number of requests per second and in flight is LLM-specific.
        self._http = ProviderHttp(
            self.name,
            client,
            rate_limiter or RateLimiter(settings.llm_requests_per_second, max_concurrent=settings.llm_max_concurrency),
            timeout=settings.llm_timeout_seconds,
            backoff=settings.retry_backoff_seconds,
        )

    async def generate(self, *, system: str, user: str, schema: dict[str, Any] | None = None) -> LLMResponse:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,  # extraction should be as repeatable as the model allows
            "max_tokens": self._max_tokens,
        }
        if self._response_format == "json_schema" and schema is not None:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "paper_evidence", "strict": True, "schema": schema}}
        else:
            body["response_format"] = {"type": "json_object"}
        if self._reasoning_effort:
            body["reasoning_effort"] = self._reasoning_effort

        try:
            response = await self._http.post(self._url, json=body, headers=self._headers)
        except ProviderError as exc:
            raise _translate(exc) from None
        return self._read(response)

    def _read(self, response: httpx.Response) -> LLMResponse:
        try:
            payload = response.json()
            choice = payload["choices"][0]
            text = choice["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError("bad_response", "unexpected response from the model endpoint") from None
        if choice.get("finish_reason") == "length":
            # The answer was cut off at max_tokens, so any JSON in it is incomplete: refuse it.
            raise LLMError("bad_response", "the model's answer was cut off (output limit reached)")
        if not isinstance(text, str) or not text.strip():
            raise LLMError("bad_response", "the model returned an empty answer")
        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        return LLMResponse(
            text=text,
            model=str(payload.get("model") or self.model),
            prompt_tokens=usage.get("prompt_tokens") if isinstance(usage.get("prompt_tokens"), int) else None,
            completion_tokens=usage.get("completion_tokens") if isinstance(usage.get("completion_tokens"), int) else None,
        )


def _translate(exc: ProviderError) -> LLMError:
    """Map the shared HTTP helper's failure onto the LLM error kinds (messages stay free of URLs and keys)."""
    if exc.kind == "timeout":
        return LLMError("timeout", "the model request timed out")
    if exc.kind == "network":
        return LLMError("unavailable", "could not reach the model endpoint")
    status = exc.status or 0
    if status == 429:
        return LLMError("rate_limited", "the model endpoint rate-limited the request")
    if status in (401, 403):
        return LLMError("auth", f"the model endpoint rejected the credentials (HTTP {status})")
    if status >= 500:
        return LLMError("unavailable", f"the model endpoint is unavailable (HTTP {status})")
    return LLMError("bad_request", f"the model endpoint rejected the request (HTTP {status})")
