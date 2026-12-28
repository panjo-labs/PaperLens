"""The evidence map: what a project's saved papers studied, side by side. Code only; no AI, no network."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.paper import Paper


def paper(pid, abstract, title, date="2024"):
    source, sid = pid.split(":", 1)
    return Paper(id=pid, title=title, authors=[], abstract=abstract, source=source, source_id=sid, publication_date=date)


TRIAL = paper("pubmed:1", "METHODS: In this randomised controlled trial, 80 adults with chronic low back pain were randomly allocated to yoga or usual care "
                          "for 12 weeks. The primary outcome was pain intensity.\nRESULTS: Pain fell more with yoga (p = 0.01).\n"
                          "CONCLUSIONS: A limitation of this study was the short follow-up. Further research is needed in older adults.", "Yoga trial")
REVIEW = paper("pubmed:2", "METHODS: We conducted a systematic review of trials in adults with chronic low back pain.\n"
                           "RESULTS: Twelve trials were included. Yoga improved pain intensity compared with no exercise.", "Yoga review")
NO_TEXT = paper("pubmed:3", None, "Untitled abstractless paper")


@pytest.fixture
def env(settings):
    with TestClient(create_app(settings)) as c:
        who = {"Authorization": "Bearer " + c.post("/auth/register", json={"email": "m@example.edu", "password": "long enough password"}).json()["token"]}
        pid = c.post("/projects", json={"name": "Map"}, headers=who).json()["id"]
        ids = [c.post(f"/projects/{pid}/papers", json={"paper": p.model_dump(mode="json")}, headers=who).json()["id"] for p in (TRIAL, REVIEW, NO_TEXT)]
        yield c, who, pid, ids


def test_the_map_lines_up_what_each_paper_studied_with_quotes(env):
    c, who, pid, (trial, review, no_text) = env
    m = c.get(f"/projects/{pid}/evidence-map", headers=who).json()

    assert m["dimensions"] == ["study design", "evidence level", "population", "intervention", "comparator", "outcomes", "sample size", "follow-up"]
    rows = {r["entry_id"]: r for r in m["rows"]}
    assert rows[trial]["cells"]["evidence level"]["value"] == "randomized trial"
    assert rows[review]["cells"]["evidence level"]["value"] == "systematic review or meta-analysis"
    assert rows[trial]["cells"]["follow-up"]["value"] == "12 weeks"
    quote = rows[trial]["cells"]["study design"]["quote"]
    assert TRIAL.abstract[quote["start"]:quote["end"]] == quote["text"]
    assert rows[no_text]["has_abstract"] is False and all(cell["value"] is None for cell in rows[no_text]["cells"].values())


def test_coverage_groups_papers_by_value_and_lists_where_nothing_was_found(env):
    c, who, pid, (trial, review, no_text) = env
    coverage = {cv["dimension"]: cv for cv in c.get(f"/projects/{pid}/evidence-map", headers=who).json()["coverage"]}

    levels = {v["value"]: v["entry_ids"] for v in coverage["evidence level"]["values"]}
    assert levels == {"randomized trial": [trial], "systematic review or meta-analysis": [review]}
    assert no_text in coverage["evidence level"]["not_found"]
    assert no_text in coverage["follow-up"]["not_found"] and review in coverage["follow-up"]["not_found"]
    for cv in coverage.values():  # each paper counted once per dimension (except outcomes: one paper may measure several)
        if cv["dimension"] == "outcomes":
            continue
        assert sorted(cv["not_found"] + [i for v in cv["values"] for i in v["entry_ids"]]) == sorted(set(cv["not_found"] + [i for v in cv["values"] for i in v["entry_ids"]]))


def test_stated_gaps_are_the_authors_sentences(env):
    c, who, pid, (trial, _, _) = env
    gaps = c.get(f"/projects/{pid}/evidence-map", headers=who).json()["stated_gaps"]
    assert {(g["entry_id"], g["kind"], g["text"]) for g in gaps} == {
        (trial, "limitation", "A limitation of this study was the short follow-up."),
        (trial, "future research", "Further research is needed in older adults.")}
    for g in gaps:
        assert TRIAL.abstract[g["start"]:g["end"]] == g["text"]


def test_the_map_says_how_to_read_it_and_handles_an_empty_project(env):
    c, who, _, _ = env
    empty = c.post("/projects", json={"name": "Empty"}, headers=who).json()["id"]
    m = c.get(f"/projects/{empty}/evidence-map", headers=who).json()
    assert m["rows"] == [] and m["stated_gaps"] == [] and m["notes"][0] == "This project has no saved papers yet."
    assert any("not that the study did not do it" in n for n in m["notes"]) and any("no AI" in n for n in m["notes"])


def test_the_map_belongs_to_the_projects_owner(env):
    c, _, pid, _ = env
    other = {"Authorization": "Bearer " + c.post("/auth/register", json={"email": "z@example.edu", "password": "long enough password"}).json()["token"]}
    assert c.get(f"/projects/{pid}/evidence-map", headers=other).status_code == 404
    assert c.get(f"/projects/{pid}/evidence-map").status_code == 401
