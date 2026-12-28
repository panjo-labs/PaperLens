from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.evidence import Evidence
from app.schemas.paper import Paper
from app.schemas.synthesis import Synthesis


# provider_status holds one entry per academic provider ("pubmed", "crossref") and, when a language model is
# configured and used, one entry per model stage under these keys. They describe the model, not retrieval.
LLM_STATUS_KEY = "llm"  # model evidence extraction
SYNTHESIS_STATUS_KEY = "synthesis"  # the cited answer
MODEL_STAGE_KEYS = frozenset({LLM_STATUS_KEY, SYNTHESIS_STATUS_KEY})


class ResearchRequest(BaseModel):
    """What the client sends to POST /research."""

    question: str = Field(min_length=3, max_length=1000)

    model_config = {"str_strip_whitespace": True}  # trim spaces before checking the length


class ProviderStatus(BaseModel):
    """How one provider (e.g. PubMed) did on this request."""

    status: Literal["ok", "error"]
    paper_count: int = 0
    error: str | None = None  # a short, safe message when status == "error"


class ResearchResponse(BaseModel):
    """What POST /research returns."""

    question: str  # the original question, as sent
    queries_used: list[str]  # the cleaned-up search text actually sent to the providers
    papers: list[Paper]  # all providers' papers combined
    provider_status: dict[str, ProviderStatus]  # one entry per provider, e.g. "pubmed", "crossref"
    # Structured evidence per paper, keyed by Paper.id and listed in the same order as `papers`. Kept
    # separate from `papers` so the retrieval model stays provider-neutral. A paper missing from this
    # dict means extraction failed for it (it is never filled with a guess).
    evidence: dict[str, Evidence] = Field(default_factory=dict)
    # The cited answer (see app/schemas/synthesis.py). None when no model is configured or the model failed;
    # provider_status["synthesis"] then says why. Papers and evidence never depend on it.
    synthesis: Synthesis | None = None
