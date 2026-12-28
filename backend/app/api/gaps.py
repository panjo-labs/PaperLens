"""The research-gap tab: a conversation per project ("/research-gap" starts one). Needs a signed-in user."""

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.workspace import current_user
from app.schemas.gaps import GapMessageIn, GapStart, GapThread
from app.schemas.workspace import User
from app.services.gap_chat import GapService
from app.services.workspace import NotFound

router = APIRouter(tags=["research gaps"])


def get_gaps(request: Request) -> GapService:
    return request.app.state.gaps


@router.get("/projects/{project_id}/research-gap", response_model=list[GapThread])
def list_discussions(project_id: int, user: User = Depends(current_user), gaps: GapService = Depends(get_gaps)):
    try:
        return gaps.list_threads(user.id, project_id)
    except NotFound as exc:
        raise HTTPException(404, f"No such {exc.args[0]}.") from None


# Always 200 once the discussion exists: a failing model gives an assistant turn that says why ("unavailable").
@router.post("/projects/{project_id}/research-gap", response_model=GapThread, status_code=201)
async def start_discussion(project_id: int, body: GapStart, user: User = Depends(current_user), gaps: GapService = Depends(get_gaps)):
    try:
        return await gaps.start(user.id, project_id, body)
    except NotFound as exc:
        raise HTTPException(404, f"No such {exc.args[0]}.") from None


@router.get("/projects/{project_id}/research-gap/{thread_id}", response_model=GapThread)
def get_discussion(project_id: int, thread_id: int, user: User = Depends(current_user), gaps: GapService = Depends(get_gaps)):
    try:
        return gaps.get_thread(user.id, project_id, thread_id)
    except NotFound as exc:
        raise HTTPException(404, f"No such {exc.args[0]}.") from None


@router.post("/projects/{project_id}/research-gap/{thread_id}/messages", response_model=GapThread)
async def reply(project_id: int, thread_id: int, body: GapMessageIn, user: User = Depends(current_user), gaps: GapService = Depends(get_gaps)):
    try:
        return await gaps.send(user.id, project_id, thread_id, body.content)
    except NotFound as exc:
        raise HTTPException(404, f"No such {exc.args[0]}.") from None
