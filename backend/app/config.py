from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# backend/.env, wherever the server is started from (uvicorn's working directory varies between a terminal, an IDE and a host).
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    """All configuration. Values come from environment variables (or a local .env file).

    Field name -> variable name: `ncbi_email` is read from NCBI_EMAIL, `pubmed_retmax` from
    PUBMED_RETMAX, and so on. Secrets are never written in code.
    """

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    ncbi_email: str  # required: NCBI asks callers to identify themselves with an email
    ncbi_api_key: SecretStr | None = None  # optional; SecretStr hides it if printed/logged
    ncbi_tool: str = "evidence-first-research-assistant"

    # Field(20, ge=1, le=100) = default 20, and the value must be between 1 and 100.
    pubmed_retmax: int = Field(20, ge=1, le=100)
    http_timeout_seconds: float = Field(10.0, gt=0)  # max seconds for ONE HTTP request
    retry_backoff_seconds: float = 0.5  # pause before the single retry
    # Hard cap on one provider's whole search (all HTTP calls, retries and waits combined).
    provider_time_budget_seconds: float = Field(18.0, gt=0, le=60)

    # Crossref's "polite pool" is selected by sending a contact address; optional, never defaulted.
    crossref_mailto: str | None = None
    crossref_rows: int = Field(20, ge=1, le=100)

    # --- Open-weight language model, reached through an OpenAI-compatible chat-completions endpoint ----------
    # The LLM is OPTIONAL: with no LLM_BASE_URL / LLM_MODEL the app uses only the deterministic extractor.
    # Nothing here names a vendor; point it at any host that serves an open-weight model this way.
    llm_base_url: str | None = None  # e.g. the provider's ".../v1" URL; must be https (http only for localhost)
    llm_model: str | None = None  # the model id as that provider spells it
    llm_api_key: SecretStr | None = None  # sent as "Authorization: Bearer ..."; never logged
    llm_timeout_seconds: float = Field(20.0, gt=0, le=120)  # per request
    llm_max_output_tokens: int = Field(1500, ge=64, le=8192)
    # "json_object" = ask for any valid JSON (works almost everywhere); "json_schema" = ask the provider to
    # enforce our schema (only for models/providers that support strict structured outputs).
    llm_response_format: Literal["json_object", "json_schema"] = "json_object"
    llm_reasoning_effort: Literal["low", "medium", "high"] | None = None  # sent only if set (reasoning models)
    llm_max_concurrency: int = Field(4, ge=1, le=16)  # simultaneous model requests
    # Spacing between request STARTS. Low values add latency (5/s delays the 5th of 5 requests by 0.8 s), so the default is
    # generous; lower it only if your provider's rate limit requires it (a 429 is retried once either way).
    llm_requests_per_second: float = Field(20.0, gt=0, le=100)
    # Only the best-ranked papers WITH an abstract are sent to the model; 0 turns the model off.
    evidence_llm_top_n: int = Field(5, ge=0, le=50)
    evidence_llm_time_budget_seconds: float = Field(30.0, gt=0, le=180)  # whole model stage, all papers together

    # --- Cited synthesis (one model request per question; needs LLM_BASE_URL and LLM_MODEL) ---------------------
    synthesis_top_k: int = Field(8, ge=0, le=20)  # best-ranked papers WITH an abstract shown to the model; 0 = off
    synthesis_max_output_tokens: int = Field(3000, ge=256, le=8192)  # an answer of several cited claims is longer
    synthesis_time_budget_seconds: float = Field(40.0, gt=0, le=180)
    # A second model request checks each claim's meaning against its quotes; claims it does not approve are dropped.
    # Turning it off halves model usage but leaves misread quotes undetected (see evaluation/SYNTHESIS_RESULTS.md).
    synthesis_verify: bool = True

    # Complete answers are remembered for this long, so the same question again costs no searches and no model calls.
    research_cache_ttl_seconds: float = Field(3600.0, ge=0, le=86400)  # 0 = no cache
    research_cache_size: int = Field(128, ge=1, le=10000)

    # OpenAlex (research network). Optional contact address for its "polite pool" and an optional key; never defaulted.
    openalex_mailto: str | None = None
    openalex_api_key: SecretStr | None = None
    openalex_requests_per_second: float = Field(5.0, gt=0, le=10)
    network_cache_days: float = Field(7.0, ge=0, le=90)  # a project's network is rebuilt after this, or when its papers change

    # SQLite file for accounts, projects, saved papers, tasks and activity (created on first start; git-ignored).
    database_path: str = str(ENV_FILE.parent / "data" / "research.db")

    # Browser origins allowed to call the API (a frontend on another port or domain), comma-separated, e.g.
    # "http://localhost:3000,https://app.example.org". Empty = no cross-origin access.
    cors_origins: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return _origin_list(self.cors_origins)

    @field_validator("ncbi_api_key", "crossref_mailto", "openalex_mailto", "openalex_api_key", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        # `NCBI_API_KEY=` / `CROSSREF_MAILTO=` in a .env file should mean "not set", not "".
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("llm_base_url", "llm_model", "llm_api_key", mode="before")
    @classmethod
    def _blank_llm_setting_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    @field_validator("llm_base_url")
    @classmethod
    def _llm_url_must_be_safe(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlparse(value)
        local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
        if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
            raise ValueError("LLM_BASE_URL must use https (plain http is allowed only for localhost)")
        if not parsed.hostname:
            raise ValueError("LLM_BASE_URL must include a host")
        return value.rstrip("/")

    @field_validator("ncbi_email", "crossref_mailto", "openalex_mailto")
    @classmethod
    def _email_looks_valid(cls, value: str | None) -> str | None:
        # A very light sanity check (not full email validation): catches typos like "bob.example.com".
        if value is None:
            return None
        value = value.strip()
        if "@" not in value:
            raise ValueError("must be a contact email address")
        return value

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_model)

    @property
    def llm_enabled(self) -> bool:
        """Model EVIDENCE EXTRACTION runs only when a model is configured AND the top-N limit is above zero."""
        return self.llm_configured and self.evidence_llm_top_n > 0

    @property
    def synthesis_enabled(self) -> bool:
        """The cited answer is written only when a model is configured AND synthesis_top_k is above zero."""
        return self.llm_configured and self.synthesis_top_k > 0

    @property
    def pubmed_requests_per_second(self) -> int:
        # NCBI E-utilities limits: 3 req/s without an API key, 10 req/s with one.
        return 10 if self.ncbi_api_key else 3

    @property
    def crossref_requests_per_second(self) -> int:
        # Limits observed in Crossref's x-rate-limit-limit / x-concurrency-limit response headers
        # (2026-10-03): public pool 1 req/s, polite pool (mailto supplied) 3 req/s.
        return 3 if self.crossref_mailto else 1


def _origin_list(value: str) -> list[str]:
    return [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]


class CorsSettings(BaseSettings):
    """Only CORS_ORIGINS. Read when the app object is built at import time, so it must never fail (no required fields)."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")
    cors_origins: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return _origin_list(self.cors_origins)


@lru_cache  # build Settings once and reuse it, instead of re-reading the environment every time
def get_settings() -> Settings:
    return Settings()
