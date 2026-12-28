"""Accounts, projects, saved papers, tasks, recent activity and the dashboard (what the API accepts and returns)."""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.paper import Paper

PaperStatus = Literal["to_read", "reading", "done"]  # the user's own progress on a paper in a project


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class AccountDeletion(BaseModel):
    password: str = Field(min_length=1, max_length=256)  # confirms it is really the account owner


class User(BaseModel):
    id: int
    email: str


class Session(BaseModel):
    user: User
    token: str  # send as "Authorization: Bearer <token>"; valid for 30 days or until logout


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)

    model_config = {"str_strip_whitespace": True}


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    archived: bool | None = None

    model_config = {"str_strip_whitespace": True}


class StatusCounts(BaseModel):
    to_read: int = 0
    reading: int = 0
    done: int = 0


class Project(BaseModel):
    id: int
    name: str
    description: str
    archived: bool
    created_at: str
    updated_at: str
    paper_counts: StatusCounts = Field(default_factory=StatusCounts)
    open_tasks: int = 0


class SavePaper(BaseModel):
    paper: Paper  # as returned by POST /research
    status: PaperStatus = "to_read"
    notes: str = Field(default="", max_length=20000)
    tags: list[str] = Field(default_factory=list, max_length=30)


class PaperUpdate(BaseModel):
    status: PaperStatus | None = None
    notes: str | None = Field(default=None, max_length=20000)
    tags: list[str] | None = Field(default=None, max_length=30)


class SavedPaper(BaseModel):
    id: int  # the entry id (a paper id may contain "/" so it is not used in URLs)
    project_id: int
    paper: Paper
    status: PaperStatus
    notes: str
    tags: list[str]
    added_at: str
    updated_at: str


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    project_id: int | None = None
    due_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")  # YYYY-MM-DD

    model_config = {"str_strip_whitespace": True}


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    done: bool | None = None
    due_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    model_config = {"str_strip_whitespace": True}


class Task(BaseModel):
    id: int
    title: str
    done: bool
    project_id: int | None
    due_date: str | None
    created_at: str
    updated_at: str


class Activity(BaseModel):
    kind: str  # e.g. "project_created", "paper_saved", "paper_status", "note_edited", "task_done"
    summary: str
    project_id: int | None
    created_at: str


class Dashboard(BaseModel):
    projects: list[Project]  # active projects, most recently updated first
    continue_reading: list[SavedPaper]  # papers marked "reading", most recently touched first
    open_tasks: list[Task]  # not done; dated ones first, soonest first
    recent_activity: list[Activity]


class Citation(BaseModel):
    entry_id: int
    paper_id: str
    style: Literal["apa", "vancouver"]
    text: str
    html: str  # the same with the journal in italics (APA)
