"""Projects, saved papers (status, notes, tags), tasks, recent activity and the dashboard."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.paper import Paper

PAPER = Paper(id="crossref:10.1/abc.def", title="Yoga for chronic low back pain: a randomized trial", authors=["Jane Smith", "Raj Patel"],
              abstract="Yoga reduced pain.", journal="Spine", publication_date="2024-03-01", doi="10.1/abc.def", source="crossref", source_id="10.1/abc.def")
OTHER = PAPER.model_copy(update={"id": "pubmed:42", "title": "Pilates at work", "source": "pubmed", "source_id": "42", "doi": None})


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def user(client, email):
    token = client.post("/auth/register", json={"email": email, "password": "long enough password"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def alice(client):
    return user(client, "alice@example.edu")


@pytest.fixture
def bob(client):
    return user(client, "bob@example.edu")


def project(client, who, name="Back pain review"):
    return client.post("/projects", json={"name": name, "description": "My thesis"}, headers=who).json()


def save(client, who, project_id, paper=PAPER, **extra):
    return client.post(f"/projects/{project_id}/papers", json={"paper": paper.model_dump(mode="json"), **extra}, headers=who)


# --- projects -----------------------------------------------------------------------------------------------------------------


def test_a_project_can_be_created_renamed_archived_and_deleted(client, alice):
    p = project(client, alice)
    assert p["name"] == "Back pain review" and p["paper_counts"] == {"to_read": 0, "reading": 0, "done": 0} and not p["archived"]

    renamed = client.patch(f"/projects/{p['id']}", json={"name": "  Yoga review  "}, headers=alice).json()
    assert renamed["name"] == "Yoga review" and renamed["description"] == "My thesis"

    client.patch(f"/projects/{p['id']}", json={"archived": True}, headers=alice)
    assert client.get("/projects", headers=alice).json() == []  # archived projects are hidden by default ...
    assert len(client.get("/projects?include_archived=true", headers=alice).json()) == 1  # ... but kept

    assert client.delete(f"/projects/{p['id']}", headers=alice).status_code == 204
    assert client.get(f"/projects/{p['id']}", headers=alice).status_code == 404


def test_another_users_project_does_not_exist_for_you(client, alice, bob):
    p = project(client, alice)
    for method, url, body in [("get", f"/projects/{p['id']}", None), ("patch", f"/projects/{p['id']}", {"name": "mine"}),
                              ("delete", f"/projects/{p['id']}", None), ("get", f"/projects/{p['id']}/papers", None),
                              ("get", f"/projects/{p['id']}/citations", None)]:
        response = client.request(method, url, json=body, headers=bob)
        assert response.status_code == 404, url
    assert save(client, bob, p["id"]).status_code == 404
    assert client.post("/tasks", json={"title": "x", "project_id": p["id"]}, headers=bob).status_code == 404
    assert client.get(f"/projects/{p['id']}", headers=alice).json()["name"] == "Back pain review"  # untouched


@pytest.mark.parametrize("body", [{"name": ""}, {"name": "   "}, {"name": "x" * 201}, {}])
def test_a_project_needs_a_sensible_name(client, alice, body):
    assert client.post("/projects", json=body, headers=alice).status_code == 422


# --- saved papers ----------------------------------------------------------------------------------------------------------------


def test_saving_updating_and_removing_a_paper(client, alice):
    p = project(client, alice)
    entry = save(client, alice, p["id"], tags=["rct", " RCT ", "  key   paper "]).json()
    assert entry["paper"]["id"] == PAPER.id and entry["status"] == "to_read" and entry["tags"] == ["rct", "key paper"]

    updated = client.patch(f"/projects/{p['id']}/papers/{entry['id']}", json={"status": "reading", "notes": "Check the dose."}, headers=alice).json()
    assert updated["status"] == "reading" and updated["notes"] == "Check the dose." and updated["tags"] == ["rct", "key paper"]
    assert client.get(f"/projects/{p['id']}", headers=alice).json()["paper_counts"] == {"to_read": 0, "reading": 1, "done": 0}

    assert client.delete(f"/projects/{p['id']}/papers/{entry['id']}", headers=alice).status_code == 204
    assert client.get(f"/projects/{p['id']}/papers", headers=alice).json() == []


def test_a_paper_can_be_saved_once_per_project(client, alice):
    p = project(client, alice)
    save(client, alice, p["id"])
    assert save(client, alice, p["id"]).status_code == 409
    other = project(client, alice, "Another project")
    assert save(client, alice, other["id"]).status_code == 201  # the same paper may live in another project


def test_papers_can_be_listed_by_status(client, alice):
    p = project(client, alice)
    save(client, alice, p["id"])
    save(client, alice, p["id"], paper=OTHER, status="done")
    assert [e["paper"]["id"] for e in client.get(f"/projects/{p['id']}/papers?status=done", headers=alice).json()] == ["pubmed:42"]
    assert client.get(f"/projects/{p['id']}/papers?status=lost", headers=alice).status_code == 422


def test_deleting_a_project_removes_its_papers_and_tasks(client, alice, settings):
    import sqlite3

    p = project(client, alice)
    save(client, alice, p["id"])
    client.post("/tasks", json={"title": "Read it", "project_id": p["id"]}, headers=alice)
    client.delete(f"/projects/{p['id']}", headers=alice)
    with sqlite3.connect(settings.database_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM project_papers").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0


# --- tasks ------------------------------------------------------------------------------------------------------------------------


def test_tasks_can_be_added_completed_rescheduled_and_deleted(client, alice):
    p = project(client, alice)
    task = client.post("/tasks", json={"title": "Draft methods", "project_id": p["id"], "due_date": "2027-01-15"}, headers=alice).json()
    assert task["done"] is False and task["due_date"] == "2027-01-15"

    done = client.patch(f"/tasks/{task['id']}", json={"done": True, "title": None}, headers=alice).json()  # a null title changes nothing
    assert done["done"] is True and done["title"] == "Draft methods"
    cleared = client.patch(f"/tasks/{task['id']}", json={"due_date": None}, headers=alice).json()
    assert cleared["due_date"] is None

    assert client.get(f"/tasks?project_id={p['id']}&include_done=false", headers=alice).json() == []
    assert client.delete(f"/tasks/{task['id']}", headers=alice).status_code == 204


@pytest.mark.parametrize("body", [{"title": ""}, {"title": "x", "due_date": "15/01/2027"}, {"title": "x", "project_id": 999}])
def test_bad_tasks_are_refused(client, alice, body):
    assert client.post("/tasks", json=body, headers=alice).status_code in (404, 422)


def test_users_cannot_see_or_change_each_others_tasks(client, alice, bob):
    task = client.post("/tasks", json={"title": "Private"}, headers=alice).json()
    assert client.get("/tasks", headers=bob).json() == []
    assert client.patch(f"/tasks/{task['id']}", json={"done": True}, headers=bob).status_code == 404
    assert client.delete(f"/tasks/{task['id']}", headers=bob).status_code == 404


# --- the dashboard --------------------------------------------------------------------------------------------------------------


def test_the_dashboard_shows_projects_what_to_resume_open_tasks_and_recent_activity(client, alice, bob):
    p = project(client, alice)
    entry = save(client, alice, p["id"]).json()
    client.patch(f"/projects/{p['id']}/papers/{entry['id']}", json={"status": "reading", "notes": "n"}, headers=alice)
    client.post("/tasks", json={"title": "Undated"}, headers=alice)
    client.post("/tasks", json={"title": "Soon", "due_date": "2027-01-02"}, headers=alice)
    finished = client.post("/tasks", json={"title": "Finished"}, headers=alice).json()
    client.patch(f"/tasks/{finished['id']}", json={"done": True}, headers=alice)
    project(client, bob, "Bob's project")

    board = client.get("/dashboard", headers=alice).json()
    assert [x["name"] for x in board["projects"]] == ["Back pain review"]  # never another user's
    assert [x["paper"]["id"] for x in board["continue_reading"]] == [PAPER.id]
    assert [t["title"] for t in board["open_tasks"]] == ["Soon", "Undated"]  # dated first; done ones left out
    kinds = [a["kind"] for a in board["recent_activity"]]
    assert kinds[0] == "task_done" and {"project_created", "paper_saved", "paper_status", "note_edited", "task_created"} <= set(kinds)
    assert 'Saved "Yoga for chronic low back pain: a randomized trial" to "Back pain review"' in [a["summary"] for a in board["recent_activity"]]


def test_a_new_users_dashboard_is_empty(client, alice):
    assert client.get("/dashboard", headers=alice).json() == {"projects": [], "continue_reading": [], "open_tasks": [], "recent_activity": []}
