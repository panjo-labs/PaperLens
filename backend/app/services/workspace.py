"""Projects, saved papers, tasks and recent activity, always scoped to one user.

Every read and write names the user: another user's project or task simply does not exist for you (NotFound), so its
existence is never revealed. Each meaningful change also records a line of recent activity for the dashboard.
"""

import json
import sqlite3

from app.schemas.paper import Paper
from app.schemas.workspace import (
    Activity,
    Dashboard,
    PaperUpdate,
    Project,
    ProjectIn,
    ProjectUpdate,
    SavedPaper,
    SavePaper,
    StatusCounts,
    Task,
    TaskIn,
    TaskUpdate,
)
from app.storage.database import Database, now

ACTIVITY_SHOWN = 20
STATUS_WORDS = {"to_read": "to read", "reading": "reading", "done": "done"}


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


def _clean_tags(tags: list[str]) -> list[str]:
    seen: list[str] = []
    for tag in tags:
        tag = " ".join(tag.split())[:50]
        if tag and tag.lower() not in (t.lower() for t in seen):
            seen.append(tag)
    return seen


def _short(title: str, limit: int = 80) -> str:
    return title if len(title) <= limit else title[: limit - 3].rstrip() + "..."


class WorkspaceService:
    def __init__(self, db: Database) -> None:
        self.db = db

    # --- activity ------------------------------------------------------------------------------------------------------

    @staticmethod
    def _log(conn: sqlite3.Connection, user_id: int, kind: str, summary: str, project_id: int | None = None) -> None:
        conn.execute("INSERT INTO activity (user_id, project_id, kind, summary, created_at) VALUES (?, ?, ?, ?, ?)",
                     (user_id, project_id, kind, summary, now()))

    # --- projects --------------------------------------------------------------------------------------------------------

    def _project_row(self, conn: sqlite3.Connection, user_id: int, project_id: int) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM projects WHERE id = ? AND user_id = ?", (project_id, user_id)).fetchone()
        if row is None:
            raise NotFound("project")
        return row

    def _project(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Project:
        counts = {r["status"]: r["n"] for r in conn.execute(
            "SELECT status, COUNT(*) AS n FROM project_papers WHERE project_id = ? GROUP BY status", (row["id"],))}
        open_tasks = conn.execute("SELECT COUNT(*) FROM tasks WHERE project_id = ? AND done = 0", (row["id"],)).fetchone()[0]
        return Project(id=row["id"], name=row["name"], description=row["description"], archived=bool(row["archived"]),
                       created_at=row["created_at"], updated_at=row["updated_at"], paper_counts=StatusCounts(**counts), open_tasks=open_tasks)

    def _touch(self, conn: sqlite3.Connection, project_id: int) -> None:
        conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now(), project_id))

    def create_project(self, user_id: int, data: ProjectIn) -> Project:
        with self.db.connect() as conn:
            stamp = now()
            cur = conn.execute("INSERT INTO projects (user_id, name, description, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                               (user_id, data.name, data.description, stamp, stamp))
            self._log(conn, user_id, "project_created", f'Created project "{data.name}"', cur.lastrowid)
            return self._project(conn, self._project_row(conn, user_id, cur.lastrowid))

    def list_projects(self, user_id: int, include_archived: bool = False) -> list[Project]:
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM projects WHERE user_id = ? AND (archived = 0 OR ?) ORDER BY updated_at DESC, id DESC",
                                (user_id, int(include_archived))).fetchall()
            return [self._project(conn, r) for r in rows]

    def get_project(self, user_id: int, project_id: int) -> Project:
        with self.db.connect() as conn:
            return self._project(conn, self._project_row(conn, user_id, project_id))

    def update_project(self, user_id: int, project_id: int, data: ProjectUpdate) -> Project:
        with self.db.connect() as conn:
            row = self._project_row(conn, user_id, project_id)
            changes = data.model_dump(exclude_none=True)
            if changes:
                if "archived" in changes:
                    changes["archived"] = int(changes["archived"])
                sets = ", ".join(f"{k} = ?" for k in changes)
                conn.execute(f"UPDATE projects SET {sets}, updated_at = ? WHERE id = ?", (*changes.values(), now(), project_id))  # keys are fixed field names
                if data.archived is not None:
                    self._log(conn, user_id, "project_archived" if data.archived else "project_restored",
                              f'{"Archived" if data.archived else "Restored"} project "{row["name"]}"', project_id)
            return self._project(conn, self._project_row(conn, user_id, project_id))

    def delete_project(self, user_id: int, project_id: int) -> None:
        with self.db.connect() as conn:
            row = self._project_row(conn, user_id, project_id)
            conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            self._log(conn, user_id, "project_deleted", f'Deleted project "{row["name"]}"')

    # --- saved papers ----------------------------------------------------------------------------------------------------

    @staticmethod
    def _saved(row: sqlite3.Row) -> SavedPaper:
        return SavedPaper(id=row["id"], project_id=row["project_id"], paper=Paper.model_validate_json(row["paper_json"]),
                          status=row["status"], notes=row["notes"], tags=json.loads(row["tags"]), added_at=row["added_at"], updated_at=row["updated_at"])

    def _entry_row(self, conn: sqlite3.Connection, user_id: int, project_id: int, entry_id: int) -> sqlite3.Row:
        self._project_row(conn, user_id, project_id)
        row = conn.execute("SELECT * FROM project_papers WHERE id = ? AND project_id = ?", (entry_id, project_id)).fetchone()
        if row is None:
            raise NotFound("paper")
        return row

    def save_paper(self, user_id: int, project_id: int, data: SavePaper) -> SavedPaper:
        with self.db.connect() as conn:
            project = self._project_row(conn, user_id, project_id)
            if conn.execute("SELECT 1 FROM project_papers WHERE project_id = ? AND paper_id = ?", (project_id, data.paper.id)).fetchone():
                raise Conflict("This paper is already in the project.")
            stamp = now()
            cur = conn.execute(
                "INSERT INTO project_papers (project_id, paper_id, paper_json, status, notes, tags, added_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (project_id, data.paper.id, data.paper.model_dump_json(), data.status, data.notes, json.dumps(_clean_tags(data.tags)), stamp, stamp))
            self._touch(conn, project_id)
            self._log(conn, user_id, "paper_saved", f'Saved "{_short(data.paper.title)}" to "{project["name"]}"', project_id)
            return self._saved(self._entry_row(conn, user_id, project_id, cur.lastrowid))

    def list_papers(self, user_id: int, project_id: int, status: str | None = None) -> list[SavedPaper]:
        with self.db.connect() as conn:
            self._project_row(conn, user_id, project_id)
            rows = conn.execute("SELECT * FROM project_papers WHERE project_id = ? AND (? IS NULL OR status = ?) ORDER BY updated_at DESC, id DESC",
                                (project_id, status, status)).fetchall()
            return [self._saved(r) for r in rows]

    def update_paper(self, user_id: int, project_id: int, entry_id: int, data: PaperUpdate) -> SavedPaper:
        with self.db.connect() as conn:
            row = self._entry_row(conn, user_id, project_id, entry_id)
            title = _short(json.loads(row["paper_json"])["title"])
            changes = data.model_dump(exclude_none=True)
            if "tags" in changes:
                changes["tags"] = json.dumps(_clean_tags(changes["tags"]))
            if changes:
                sets = ", ".join(f"{k} = ?" for k in changes)
                conn.execute(f"UPDATE project_papers SET {sets}, updated_at = ? WHERE id = ?", (*changes.values(), now(), entry_id))  # fixed field names
                self._touch(conn, project_id)
                if data.status is not None and data.status != row["status"]:
                    self._log(conn, user_id, "paper_status", f'Marked "{title}" as {STATUS_WORDS[data.status]}', project_id)
                if data.notes is not None and data.notes != row["notes"]:
                    self._log(conn, user_id, "note_edited", f'Edited notes on "{title}"', project_id)
            return self._saved(self._entry_row(conn, user_id, project_id, entry_id))

    def remove_paper(self, user_id: int, project_id: int, entry_id: int) -> None:
        with self.db.connect() as conn:
            row = self._entry_row(conn, user_id, project_id, entry_id)
            conn.execute("DELETE FROM project_papers WHERE id = ?", (entry_id,))
            self._touch(conn, project_id)
            self._log(conn, user_id, "paper_removed", f'Removed "{_short(json.loads(row["paper_json"])["title"])}"', project_id)

    def papers_for_citation(self, user_id: int, project_id: int) -> list[SavedPaper]:
        """Every saved paper of the project, oldest first (a stable order for a reference list)."""
        with self.db.connect() as conn:
            self._project_row(conn, user_id, project_id)
            rows = conn.execute("SELECT * FROM project_papers WHERE project_id = ? ORDER BY added_at, id", (project_id,)).fetchall()
            return [self._saved(r) for r in rows]

    # --- tasks ------------------------------------------------------------------------------------------------------------

    @staticmethod
    def _task(row: sqlite3.Row) -> Task:
        return Task(id=row["id"], title=row["title"], done=bool(row["done"]), project_id=row["project_id"], due_date=row["due_date"],
                    created_at=row["created_at"], updated_at=row["updated_at"])

    def _task_row(self, conn: sqlite3.Connection, user_id: int, task_id: int) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id)).fetchone()
        if row is None:
            raise NotFound("task")
        return row

    def create_task(self, user_id: int, data: TaskIn) -> Task:
        with self.db.connect() as conn:
            if data.project_id is not None:
                self._project_row(conn, user_id, data.project_id)  # a task can only belong to one of YOUR projects
            stamp = now()
            cur = conn.execute("INSERT INTO tasks (user_id, project_id, title, due_date, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                               (user_id, data.project_id, data.title, data.due_date, stamp, stamp))
            self._log(conn, user_id, "task_created", f'Added task "{_short(data.title)}"', data.project_id)
            return self._task(self._task_row(conn, user_id, cur.lastrowid))

    def list_tasks(self, user_id: int, project_id: int | None = None, include_done: bool = True) -> list[Task]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tasks WHERE user_id = ? AND (? IS NULL OR project_id = ?) AND (done = 0 OR ?) "
                "ORDER BY done, due_date IS NULL, due_date, created_at DESC", (user_id, project_id, project_id, int(include_done))).fetchall()
            return [self._task(r) for r in rows]

    def update_task(self, user_id: int, task_id: int, data: TaskUpdate) -> Task:
        with self.db.connect() as conn:
            row = self._task_row(conn, user_id, task_id)
            # Only the due date may be cleared with null; a null title or done flag means "no change".
            changes = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None or k == "due_date"}
            if "done" in changes:
                changes["done"] = int(bool(changes["done"]))
            if changes:
                sets = ", ".join(f"{k} = ?" for k in changes)
                conn.execute(f"UPDATE tasks SET {sets}, updated_at = ? WHERE id = ?", (*changes.values(), now(), task_id))  # fixed field names
                if data.done and not row["done"]:
                    self._log(conn, user_id, "task_done", f'Completed task "{_short(row["title"])}"', row["project_id"])
            return self._task(self._task_row(conn, user_id, task_id))

    def delete_task(self, user_id: int, task_id: int) -> None:
        with self.db.connect() as conn:
            self._task_row(conn, user_id, task_id)
            conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))

    # --- dashboard ---------------------------------------------------------------------------------------------------------

    def dashboard(self, user_id: int) -> Dashboard:
        with self.db.connect() as conn:
            projects = [self._project(conn, r) for r in conn.execute(
                "SELECT * FROM projects WHERE user_id = ? AND archived = 0 ORDER BY updated_at DESC, id DESC LIMIT 10", (user_id,))]
            reading = [self._saved(r) for r in conn.execute(
                "SELECT pp.* FROM project_papers pp JOIN projects p ON p.id = pp.project_id "
                "WHERE p.user_id = ? AND p.archived = 0 AND pp.status = 'reading' ORDER BY pp.updated_at DESC LIMIT 10", (user_id,))]
            tasks = [self._task(r) for r in conn.execute(
                "SELECT * FROM tasks WHERE user_id = ? AND done = 0 ORDER BY due_date IS NULL, due_date, created_at DESC LIMIT 20", (user_id,))]
            activity = [Activity(kind=r["kind"], summary=r["summary"], project_id=r["project_id"], created_at=r["created_at"]) for r in conn.execute(
                "SELECT * FROM activity WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT ?", (user_id, ACTIVITY_SHOWN))]
        return Dashboard(projects=projects, continue_reading=reading, open_tasks=tasks, recent_activity=activity)
