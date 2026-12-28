"""Accounts, projects (with saved papers and notes), tasks, the dashboard and the citation manager.

Every route except register/login needs "Authorization: Bearer <token>". Handlers are plain `def` functions: FastAPI runs
them in a worker thread, so SQLite work never blocks the event loop that serves searches.
"""

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse

from app.schemas.evidence_map import EvidenceMap
from app.schemas.workspace import (
    Citation,
    Credentials,
    Dashboard,
    PaperStatus,
    AccountDeletion,
    PasswordChange,
    PaperUpdate,
    Project,
    ProjectIn,
    ProjectUpdate,
    SavedPaper,
    SavePaper,
    Session,
    Task,
    TaskIn,
    TaskUpdate,
    User,
)
from app.services.auth import AuthError, AuthService
from app.services.citations import EXPORTS, STYLES
from app.services.evidence_map import EvidenceMapService
from app.services.workspace import Conflict, NotFound, WorkspaceService

router = APIRouter()


def get_auth(request: Request) -> AuthService:
    return request.app.state.auth


def get_workspace(request: Request) -> WorkspaceService:
    return request.app.state.workspace


def _bearer(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "Please sign in.", headers={"WWW-Authenticate": "Bearer"})
    return token.strip()


def current_user(authorization: str | None = Header(default=None), auth: AuthService = Depends(get_auth)) -> User:
    user = auth.user_for_token(_bearer(authorization))
    if user is None:
        raise HTTPException(401, "Your session has expired. Please sign in again.", headers={"WWW-Authenticate": "Bearer"})
    return User(**user)


def _not_found(exc: NotFound) -> HTTPException:
    return HTTPException(404, f"No such {exc.args[0]}.")


# --- accounts ------------------------------------------------------------------------------------------------------------------


@router.post("/auth/register", response_model=Session, status_code=201, tags=["accounts"])
def register(body: Credentials, auth: AuthService = Depends(get_auth)) -> Session:
    try:
        user, token = auth.register(body.email, body.password)
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from None
    return Session(user=User(**user), token=token)


@router.post("/auth/login", response_model=Session, tags=["accounts"])
def login(body: Credentials, auth: AuthService = Depends(get_auth)) -> Session:
    try:
        user, token = auth.login(body.email, body.password)
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from None
    return Session(user=User(**user), token=token)


@router.post("/auth/logout", status_code=204, tags=["accounts"])
def logout(authorization: str | None = Header(default=None), auth: AuthService = Depends(get_auth)) -> Response:
    auth.logout(_bearer(authorization))
    return Response(status_code=204)


@router.get("/auth/me", response_model=User, tags=["accounts"])
def me(user: User = Depends(current_user)) -> User:
    return user


@router.post("/auth/password", status_code=204, tags=["accounts"])
def change_password(body: PasswordChange, authorization: str | None = Header(default=None), user: User = Depends(current_user),
                    auth: AuthService = Depends(get_auth)) -> Response:
    """Change the password (the current one is required). Every other session is signed out."""
    try:
        auth.change_password(user.id, _bearer(authorization), body.current_password, body.new_password)
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from None
    return Response(status_code=204)


@router.delete("/auth/me", status_code=204, tags=["accounts"])
def delete_account(body: AccountDeletion, user: User = Depends(current_user), auth: AuthService = Depends(get_auth)) -> Response:
    """Delete the account and everything in it (projects, saved papers, notes, tasks, activity). Cannot be undone."""
    try:
        auth.delete_account(user.id, body.password)
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from None
    return Response(status_code=204)


# --- dashboard and projects ----------------------------------------------------------------------------------------------------


@router.get("/dashboard", response_model=Dashboard, tags=["workspace"])
def dashboard(user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)) -> Dashboard:
    return ws.dashboard(user.id)


@router.get("/projects", response_model=list[Project], tags=["workspace"])
def list_projects(include_archived: bool = False, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)):
    return ws.list_projects(user.id, include_archived)


@router.post("/projects", response_model=Project, status_code=201, tags=["workspace"])
def create_project(body: ProjectIn, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)):
    return ws.create_project(user.id, body)


@router.get("/projects/{project_id}", response_model=Project, tags=["workspace"])
def get_project(project_id: int, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)):
    try:
        return ws.get_project(user.id, project_id)
    except NotFound as exc:
        raise _not_found(exc) from None


@router.patch("/projects/{project_id}", response_model=Project, tags=["workspace"])
def update_project(project_id: int, body: ProjectUpdate, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)):
    try:
        return ws.update_project(user.id, project_id, body)
    except NotFound as exc:
        raise _not_found(exc) from None


@router.delete("/projects/{project_id}", status_code=204, tags=["workspace"])
def delete_project(project_id: int, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)) -> Response:
    try:
        ws.delete_project(user.id, project_id)
    except NotFound as exc:
        raise _not_found(exc) from None
    return Response(status_code=204)


# --- saved papers (the working list) ---------------------------------------------------------------------------------------------


@router.get("/projects/{project_id}/papers", response_model=list[SavedPaper], tags=["workspace"])
def list_papers(project_id: int, status: PaperStatus | None = None, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)):
    try:
        return ws.list_papers(user.id, project_id, status)
    except NotFound as exc:
        raise _not_found(exc) from None


@router.post("/projects/{project_id}/papers", response_model=SavedPaper, status_code=201, tags=["workspace"])
def save_paper(project_id: int, body: SavePaper, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)):
    try:
        return ws.save_paper(user.id, project_id, body)
    except NotFound as exc:
        raise _not_found(exc) from None
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from None


@router.patch("/projects/{project_id}/papers/{entry_id}", response_model=SavedPaper, tags=["workspace"])
def update_paper(project_id: int, entry_id: int, body: PaperUpdate, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)):
    try:
        return ws.update_paper(user.id, project_id, entry_id, body)
    except NotFound as exc:
        raise _not_found(exc) from None


@router.delete("/projects/{project_id}/papers/{entry_id}", status_code=204, tags=["workspace"])
def remove_paper(project_id: int, entry_id: int, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)) -> Response:
    try:
        ws.remove_paper(user.id, project_id, entry_id)
    except NotFound as exc:
        raise _not_found(exc) from None
    return Response(status_code=204)


# --- tasks ------------------------------------------------------------------------------------------------------------------------


@router.get("/tasks", response_model=list[Task], tags=["workspace"])
def list_tasks(project_id: int | None = None, include_done: bool = True, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)):
    return ws.list_tasks(user.id, project_id, include_done)


@router.post("/tasks", response_model=Task, status_code=201, tags=["workspace"])
def create_task(body: TaskIn, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)):
    try:
        return ws.create_task(user.id, body)
    except NotFound as exc:
        raise _not_found(exc) from None


@router.patch("/tasks/{task_id}", response_model=Task, tags=["workspace"])
def update_task(task_id: int, body: TaskUpdate, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)):
    try:
        return ws.update_task(user.id, task_id, body)
    except NotFound as exc:
        raise _not_found(exc) from None


@router.delete("/tasks/{task_id}", status_code=204, tags=["workspace"])
def delete_task(task_id: int, user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)) -> Response:
    try:
        ws.delete_task(user.id, task_id)
    except NotFound as exc:
        raise _not_found(exc) from None
    return Response(status_code=204)


# --- research gaps: the evidence map ---------------------------------------------------------------------------------------------


@router.get("/projects/{project_id}/evidence-map", response_model=EvidenceMap, tags=["research gaps"])
def evidence_map(project_id: int, request: Request, user: User = Depends(current_user)) -> EvidenceMap:
    """What the project's saved papers studied, side by side, with the gaps their authors state. Built by code; no AI."""
    service: EvidenceMapService = request.app.state.evidence_map
    try:
        return service.build(user.id, project_id)
    except NotFound as exc:
        raise _not_found(exc) from None


# --- citation manager --------------------------------------------------------------------------------------------------------------


@router.get("/projects/{project_id}/citations", response_model=list[Citation], tags=["citations"])
def citations(project_id: int, style: str = Query("apa", pattern="^(apa|vancouver)$"), user: User = Depends(current_user),
              ws: WorkspaceService = Depends(get_workspace)) -> list[Citation]:
    """Every saved paper of the project as a formatted reference (APA 7 or Vancouver), in the order they were added."""
    try:
        entries = ws.papers_for_citation(user.id, project_id)
    except NotFound as exc:
        raise _not_found(exc) from None
    out = []
    for entry in entries:
        text, html = STYLES[style](entry.paper)
        out.append(Citation(entry_id=entry.id, paper_id=entry.paper.id, style=style, text=text, html=html))
    return out


@router.get("/projects/{project_id}/citations/export", response_class=PlainTextResponse, tags=["citations"])
def export_citations(project_id: int, format: str = Query(..., pattern="^(bibtex|ris)$"), entry_ids: list[int] | None = Query(None),
                     user: User = Depends(current_user), ws: WorkspaceService = Depends(get_workspace)) -> Response:
    """The project's papers (or only `entry_ids`) as a BibTeX or RIS file for LaTeX, Zotero, Mendeley or EndNote."""
    try:
        entries = ws.papers_for_citation(user.id, project_id)
    except NotFound as exc:
        raise _not_found(exc) from None
    if entry_ids:
        entries = [e for e in entries if e.id in set(entry_ids)]
    render, media_type, extension = EXPORTS[format]
    return Response(render([e.paper for e in entries]), media_type=f"{media_type}; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="project-{project_id}.{extension}"'})
