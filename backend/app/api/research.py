import json
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.schemas.research import MODEL_STAGE_KEYS, ResearchRequest, ResearchResponse
from app.services.orchestrator import ResearchOrchestrator
from app.services.query_processor import InvalidQueryError

router = APIRouter()
logger = logging.getLogger(__name__)

# What each streamed stage carries (the final "done" event carries the whole response).
_STAGE_FIELDS = {
    "papers": {"question", "queries_used", "papers", "provider_status"},
    "evidence": {"evidence", "provider_status"},
    "synthesis_started": set(),
    "synthesis": {"synthesis", "provider_status"},
}


def get_orchestrator(request: Request) -> ResearchOrchestrator:
    # The orchestrator is created at startup (see main.py). Tests swap it via dependency_overrides.
    return request.app.state.orchestrator


# This layer is deliberately thin: validate the request, call the orchestrator, pick the HTTP
# status. All the real research logic lives in the services/providers layers.
@router.post(
    "/research",
    response_model=ResearchResponse,
    responses={502: {"model": ResearchResponse, "description": "Every provider failed."}},
)
async def research(
    body: ResearchRequest, orchestrator: ResearchOrchestrator = Depends(get_orchestrator)
):
    # FastAPI has already rejected bad bodies (wrong type, too short/long) with a 422.
    try:
        result = await orchestrator.research(body.question)
    except InvalidQueryError as exc:
        # Valid JSON, but nothing searchable in it (e.g. "What is it?").
        raise HTTPException(status_code=422, detail=str(exc)) from None

    # Only RETRIEVAL providers decide between 200 and 502: a failing language model (extraction or synthesis) never
    # turns a successful search into an error (the papers and their rule-based evidence are still returned).
    if _all_providers_failed(result):
        # Every provider failed -> 502 ("bad gateway") so an outage isn't hidden as an empty 200.
        # Same body shape, so clients can still read per-provider errors.
        return JSONResponse(status_code=502, content=result.model_dump(mode="json"))
    # Success, including "no results" and "one provider failed but another worked".
    return result


def _all_providers_failed(result: ResearchResponse) -> bool:
    statuses = [status for key, status in result.provider_status.items() if key not in MODEL_STAGE_KEYS]
    return bool(statuses) and all(s.status == "error" for s in statuses)


def _event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# Server-Sent Events: the same workflow as POST /research, sent stage by stage so a client can show papers while the
# answer is still being written. Only CHECKED results are sent: the answer arrives whole, after verification, never as
# unchecked text. Events: papers, evidence, synthesis_started, synthesis (only when a model is configured), done; or
# error if something unexpected breaks mid-stream. A question with no searchable terms is still a plain 422.
@router.post("/research/stream", response_class=StreamingResponse)
async def research_stream(body: ResearchRequest, orchestrator: ResearchOrchestrator = Depends(get_orchestrator)):
    try:
        processed = orchestrator.prepare(body.question)
    except InvalidQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    async def events() -> AsyncIterator[str]:
        try:
            async for stage, response in orchestrator.stages(processed):
                if stage == "done":
                    data = response.model_dump(mode="json")
                else:
                    data = response.model_dump(mode="json", include=_STAGE_FIELDS[stage])
                data["all_providers_failed"] = _all_providers_failed(response)  # the HTTP status is already 200 once streaming starts
                yield _event(stage, data)
        except Exception:
            logger.exception("The research stream failed")
            yield _event("error", {"detail": "An unexpected error stopped the research. Please try again."})

    # no-cache / no buffering: proxies must pass each event on immediately.
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
