"""The research network tab of a project: one response for the Papers, Graph and Researchers views, plus researcher profiles."""

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.workspace import current_user
from app.providers.base import ProviderError
from app.schemas.network import ProjectNetwork, ResearcherProfile
from app.schemas.workspace import User
from app.services.network import NetworkService, _unavailable_reason
from app.services.workspace import NotFound

router = APIRouter(tags=["research network"])


def get_network(request: Request) -> NetworkService:
    return request.app.state.network


# 200 even when OpenAlex fails: `status` is then "unavailable" and `reasons` says why. `refresh=true` rebuilds the cached network.
@router.get("/projects/{project_id}/network", response_model=ProjectNetwork)
async def project_network(project_id: int, refresh: bool = False, user: User = Depends(current_user), service: NetworkService = Depends(get_network)):
    try:
        return await service.network(user.id, project_id, refresh)
    except NotFound as exc:
        raise HTTPException(404, f"No such {exc.args[0]}.") from None


@router.get("/projects/{project_id}/network/researchers/{author_id}", response_model=ResearcherProfile)
async def researcher_profile(project_id: int, author_id: str, user: User = Depends(current_user), service: NetworkService = Depends(get_network)):
    try:
        return await service.researcher(user.id, project_id, author_id)
    except NotFound as exc:
        raise HTTPException(404, f"No such {exc.args[0]} in this project's network.") from None
    except ProviderError as exc:
        raise HTTPException(503, _unavailable_reason(exc)) from None
