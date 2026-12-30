"""Create (or refresh) local demo accounts with real projects, papers, tasks and activity.

Run while the API is up:   python backend/scripts/seed_demo.py   [--profile full|starter|all] [--api URL]

Profiles: "full" is a busy student (demo@paperlens.test); "starter" has one project with three papers worked on
(student@paperlens.test). Both use the password below.

It only uses the public API. Papers come from real PubMed/Crossref searches (the stream is closed after the
"papers" event, so no language-model quota is used). Running it again deletes the demo projects and tasks and
creates them fresh. This is a local demo account for trying the app, not a real user.
"""

import argparse
import json
import sys
from datetime import date, timedelta

import httpx

DEMO_PASSWORD = "paperlens-demo"  # local demo only, shared by both demo accounts

# Each paper: (status, tags, write a note?). Notes quote the paper's own abstract, so nothing in them is made up.
FULL = {  # a busy student: three projects, many papers, an overdue task
    "email": "demo@paperlens.test",
    "projects": [
        {"name": "Vitamin D and falls in older adults",
         "question": "Does vitamin D supplementation reduce falls in older adults?",
         "papers": [("done", ["include"], True), ("done", [], False), ("reading", [], False), ("reading", [], False),
                    ("to_read", [], False), ("to_read", [], False), ("to_read", [], False)]},
        {"name": "CBT for insomnia",
         "question": "Is cognitive behavioural therapy effective for insomnia?",
         "papers": [("done", ["include"], True), ("reading", [], False), ("to_read", [], False),
                    ("to_read", [], False), ("to_read", [], False)]},
        {"name": "Exercise for knee osteoarthritis",
         "question": "Does exercise improve pain and function in knee osteoarthritis?",
         "papers": [("done", [], False), ("done", [], False), ("done", [], False), ("reading", [], False)]},
    ],
    "tasks": [  # (title, project index or None, days from today or None, done)
        ("Screen remaining vitamin D abstracts", 0, -2, False),  # overdue, to show that state
        ("Compare the two largest falls meta-analyses", 0, 3, False),
        ("Export Vancouver references for the CBT-I essay", 1, 6, False),
        ("Ask supervisor about including protocols", None, None, False),
        ("Draft the knee osteoarthritis summary paragraph", 2, 10, False),
    ],
}

STARTER = {  # a student who has just begun: one project, three papers actually worked on
    "email": "student@paperlens.test",
    "projects": [
        {"name": "Yoga for chronic low back pain",
         "question": "Does yoga reduce chronic low back pain?",
         "papers": [("done", ["include", "key paper"], True), ("done", ["include"], True), ("reading", ["check methods"], True)]},
    ],
    "tasks": [
        ("Read the first two papers in full", 0, -1, True),
        ("Finish the third paper and decide include or exclude", 0, 2, False),
        ("Export APA references for the assignment", 0, 5, False),
    ],
}

PROFILES = {"full": [FULL], "starter": [STARTER], "all": [FULL, STARTER]}
TODAY = date.today()


def note_for(paper: dict, status: str) -> str:
    """A study note built from the paper's own words: its last abstract sentence, quoted, plus a reading status."""
    sentences = [s.strip() for s in (paper.get("abstract") or "").replace("\n", " ").split(". ") if s.strip()]
    quote = f'Abstract ends: "{sentences[-1].rstrip(".")}."' if sentences else "No abstract available; read the full text."
    action = "Read in full. Decide where it fits in the review." if status == "done" else "Halfway. Check the methods before deciding."
    return f"{quote}\n\n{action}"


def papers_for(client: httpx.Client, question: str) -> list[dict]:
    with client.stream("POST", "/research/stream", json={"question": question}, timeout=60) as response:
        response.raise_for_status()
        event = None
        for line in response.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: ") and event == "papers":
                return json.loads(line[6:])["papers"]
    return []


def seed(client: httpx.Client, profile: dict) -> None:
    email = profile["email"]
    client.headers.pop("Authorization", None)
    login = client.post("/auth/login", json={"email": email, "password": DEMO_PASSWORD})
    if login.status_code != 200:
        login = client.post("/auth/register", json={"email": email, "password": DEMO_PASSWORD})
    login.raise_for_status()
    client.headers["Authorization"] = f"Bearer {login.json()['token']}"

    # Start clean so the demo looks the same every time.
    for project in client.get("/projects").json():
        client.delete(f"/projects/{project['id']}").raise_for_status()
    for task in client.get("/tasks").json():
        client.delete(f"/tasks/{task['id']}").raise_for_status()

    project_ids = []
    for spec in profile["projects"]:
        project = client.post("/projects", json={"name": spec["name"]}).json()
        project_ids.append(project["id"])
        papers = papers_for(client, spec["question"])
        if not papers:
            sys.exit(f"No papers came back for: {spec['question']} (are PubMed and Crossref reachable?)")
        for paper, (status, tags, with_note) in zip(papers, spec["papers"]):
            entry = client.post(f"/projects/{project['id']}/papers", json={"paper": paper}).json()
            update = {"status": status, "tags": tags} if status != "to_read" or tags else {}
            if with_note:
                update["notes"] = note_for(paper, status)
            if update:
                client.patch(f"/projects/{project['id']}/papers/{entry['id']}", json=update).raise_for_status()
        print(f"  {spec['name']}: {min(len(papers), len(spec['papers']))} papers")

    for title, index, days, done in profile["tasks"]:
        due = (TODAY + timedelta(days=days)).isoformat() if days is not None else None
        project_id = project_ids[index] if index is not None else None
        task = client.post("/tasks", json={"title": title, "project_id": project_id, "due_date": due}).json()
        if done:
            client.patch(f"/tasks/{task['id']}", json={"done": True}).raise_for_status()
    print(f"  {len(profile['tasks'])} tasks")
    print(f"Demo account ready: {email}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--profile", choices=PROFILES, default="all", help="full (busy student), starter (3 papers) or all")
    args = parser.parse_args()
    with httpx.Client(base_url=args.api, timeout=30) as client:
        for profile in PROFILES[args.profile]:
            seed(client, profile)


if __name__ == "__main__":
    main()
