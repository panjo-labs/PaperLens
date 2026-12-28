import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.compare import router as compare_router
from app.api.gaps import router as gaps_router
from app.api.network import router as network_router
from app.api.research import router as research_router
from app.api.workspace import router as workspace_router
from app.config import CorsSettings, Settings, get_settings
from app.llm.open_weight import OpenWeightLLMProvider
from app.providers.crossref import CrossrefProvider
from app.providers.openalex import OpenAlexClient
from app.providers.pubmed import PubMedProvider
from app.services.evidence.llm_extractor import LLMEvidenceExtractor
from app.services.evidence.rule_based import RuleBasedEvidenceExtractor
from app.services.auth import AuthService
from app.services.comparison import ComparisonService
from app.services.gap_chat import GapDiscussant, GapService
from app.services.network import NetworkService
from app.services.orchestrator import ResearchOrchestrator, ResponseCache
from app.services.synthesis import EvidenceSynthesizer
from app.services.verification import ClaimVerifier
from app.services.workspace import WorkspaceService
from app.storage.database import Database


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI app. Tests pass their own `settings`; production reads the environment."""
    # httpx logs full request URLs at INFO, which would include the NCBI API key.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # Our own progress lines (timings, failure kinds; never keys or prompts). uvicorn sets up only its own loggers.
    app_logger = logging.getLogger("app")
    if not app_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
        app_logger.addHandler(handler)
        app_logger.setLevel(logging.INFO)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Runs once at startup (before `yield`) and once at shutdown (after it).
        resolved = settings or get_settings()
        # ONE HTTP client shared by all providers: it reuses connections, which is faster.
        # The `async with` closes it cleanly when the app shuts down.
        async with httpx.AsyncClient(timeout=resolved.http_timeout_seconds) as client:
            # The language model is optional: with no LLM_BASE_URL / LLM_MODEL (or EVIDENCE_LLM_TOP_N=0) the app
            # behaves exactly as before, with deterministic evidence only.
            llm_extractor = LLMEvidenceExtractor(OpenWeightLLMProvider(client, resolved)) if resolved.llm_enabled else None
            # The cited answer uses the same model with a larger output allowance (several claims with quotes).
            synthesizer = analyst = discussant = None
            if resolved.synthesis_enabled:
                synthesis_settings = resolved.model_copy(update={"llm_max_output_tokens": resolved.synthesis_max_output_tokens})
                verifier = ClaimVerifier(OpenWeightLLMProvider(client, resolved)) if resolved.synthesis_verify else None
                drafting = OpenWeightLLMProvider(client, synthesis_settings)
                synthesizer = EvidenceSynthesizer(drafting, top_k=resolved.synthesis_top_k, verifier=verifier)
                compare_verifier = ClaimVerifier(OpenWeightLLMProvider(client, resolved), full_text=True) if resolved.synthesis_verify else None
                analyst = EvidenceSynthesizer(drafting, top_k=4, verifier=compare_verifier, mode="compare")  # differences and possible gaps
                discussant = GapDiscussant(drafting, compare_verifier)  # the research-gap conversation
            # To add a new source later, add its provider to this list - nothing else changes.
            app.state.orchestrator = ResearchOrchestrator(
                [PubMedProvider(client, resolved), CrossrefProvider(client, resolved)],
                provider_time_budget=resolved.provider_time_budget_seconds,
                evidence_extractor=RuleBasedEvidenceExtractor(),  # deterministic, no model, no network
                llm_extractor=llm_extractor,
                evidence_llm_top_n=resolved.evidence_llm_top_n,
                llm_time_budget=resolved.evidence_llm_time_budget_seconds,
                synthesizer=synthesizer,
                synthesis_time_budget=resolved.synthesis_time_budget_seconds,
                cache=ResponseCache(resolved.research_cache_ttl_seconds, resolved.research_cache_size) if resolved.research_cache_ttl_seconds else None,
            )
            database = Database(resolved.database_path)  # creates the tables on first start
            app.state.auth, app.state.workspace = AuthService(database), WorkspaceService(database)
            app.state.network = NetworkService(database, app.state.workspace, OpenAlexClient(client, resolved), resolved.network_cache_days)
            app.state.gaps = GapService(database, app.state.workspace, discussant, resolved.synthesis_time_budget_seconds)
            app.state.comparison = ComparisonService(RuleBasedEvidenceExtractor(), analyst, resolved.synthesis_time_budget_seconds)
            yield

    app = FastAPI(title="Evidence-first Research Assistant", lifespan=lifespan)
    app.include_router(research_router)
    app.include_router(compare_router)
    app.include_router(workspace_router)
    app.include_router(gaps_router)
    app.include_router(network_router)
    # Let a browser frontend on another origin call the API. Only the configured origins, only what the API uses.
    origins = (settings or CorsSettings()).cors_origin_list
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "PATCH", "DELETE"],
                           allow_headers=["Content-Type", "Authorization"], expose_headers=["Content-Disposition"])

    @app.get("/health")
    async def health() -> dict[str, str]:
        # Lets Render (or you) check that the server is alive.
        return {"status": "ok"}

    return app


app = create_app()  # the object that `uvicorn app.main:app` runs
