"""The research network (OpenAlex). OpenAlex is mocked with respx: nothing here calls the real API."""

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.main import create_app
from app.schemas.paper import Paper

OA = "https://api.openalex.org"


def work(wid, title, year=2020, doi=None, pmid=None, refs=(), related=(), authors=(), source=("S1", "Spine"), cited=10):
    return {"id": f"https://openalex.org/{wid}", "title": title, "publication_year": year, "cited_by_count": cited,
            "doi": f"https://doi.org/{doi}" if doi else None, "ids": {"pmid": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}"} if pmid else {},
            "referenced_works": [f"https://openalex.org/{r}" for r in refs], "related_works": [f"https://openalex.org/{r}" for r in related],
            "primary_location": {"source": {"id": f"https://openalex.org/{source[0]}", "display_name": source[1]}} if source else None,
            "biblio": {"volume": "12", "issue": "3", "first_page": "100", "last_page": "110"},
            "authorships": [{"author": {"id": f"https://openalex.org/{a}", "display_name": name, "orcid": None},
                             "institutions": [{"id": f"https://openalex.org/{i}", "display_name": inst, "country_code": "GB"}] if i else []}
                            for a, name, i, inst in authors]}


W1 = work("W1", "Yoga trial", doi="10.1/a", pmid="111", refs=["W10", "W11", "W2"], related=["W20"],
          authors=[("A1", "Ann Lee", "I1", "Oxford"), ("A2", "Bo Chen", "I1", "Oxford")])
W2 = work("W2", "Yoga review", pmid="222", refs=["W10"], related=["W20", "W1"], source=("S2", "BMJ"),
          authors=[("A2", "Bo Chen", "I1", "Oxford"), ("A3", "Cy Diaz", "I2", "Lima")])
W10 = work("W10", "Old trial", year=2010, refs=["W11"], cited=500)
W11 = work("W11", "Older trial", year=2005, cited=900)
W20 = work("W20", "Pilates trial", year=2019)
W30 = work("W30", "Follow-up study", year=2023, refs=["W1"], authors=[("A1", "Ann Lee", None, None)], cited=3)
WORKS = {w["id"].rsplit("/", 1)[-1]: w for w in (W1, W2, W10, W11, W20, W30)}


def saved(pid, doi=None, source="pubmed", sid="1", title="T"):
    return Paper(id=f"{source}:{sid}", title=title, authors=[], doi=doi, source=source, source_id=sid)


PAPERS = [saved("a", doi="10.1/a", source="crossref", sid="10.1/a", title="Yoga trial"), saved("b", sid="222", title="Yoga review"),
          saved("c", doi="10.9/missing", source="crossref", sid="10.9/missing", title="Unknown paper")]


def openalex(request: httpx.Request) -> httpx.Response:
    params = request.url.params
    if request.url.path.startswith("/authors/"):
        return httpx.Response(200, json={"id": "https://openalex.org/A2", "display_name": "Bo Chen", "orcid": "https://orcid.org/0000-1",
                                         "works_count": 42, "cited_by_count": 900, "summary_stats": {"h_index": 15},
                                         "last_known_institutions": [{"display_name": "Oxford", "country_code": "GB"}]})
    key, _, values = params["filter"].partition(":")
    values = values.split("|")
    if key == "doi":
        hits = [w for w in WORKS.values() if w["doi"] and w["doi"].replace("https://doi.org/", "") in values]
    elif key == "pmid":
        hits = [w for w in WORKS.values() if w["ids"].get("pmid", "").rsplit("/", 1)[-1] in values]
    elif key == "openalex":
        hits = [WORKS[v] for v in values if v in WORKS]
    elif key == "cites":
        hits = [w for w in WORKS.values() if any(r.rsplit("/", 1)[-1] in values for r in w["referenced_works"]) and w["id"].endswith("W30")]
    elif key == "author.id":
        hits = [W1, W2]
    else:
        hits = []
    return httpx.Response(200, json={"results": hits})


@pytest.fixture
def env(settings):
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(url__startswith=OA).mock(side_effect=openalex)
        with TestClient(create_app(settings)) as c:
            token = c.post("/auth/register", json={"email": "n@example.edu", "password": "long enough password"}).json()["token"]
            who = {"Authorization": f"Bearer {token}"}
            pid = c.post("/projects", json={"name": "Net"}, headers=who).json()["id"]
            for p in PAPERS:
                c.post(f"/projects/{pid}/papers", json={"paper": p.model_dump(mode="json")}, headers=who)
            yield c, who, pid, route, mock


def edges(net, kind):
    return {(e["source"], e["target"]) for e in net["edges"] if e["type"] == kind}


def test_the_network_connects_papers_researchers_journals_and_institutions(env):
    c, who, pid, route, _ = env
    net = c.get(f"/projects/{pid}/network", headers=who).json()

    assert net["status"] == "built" and net["source"].startswith("OpenAlex")
    roles = {p["id"]: p["role"] for p in net["papers"]}
    assert roles == {"W1": "saved", "W2": "saved", "W10": "reference", "W11": "reference", "W20": "related", "W30": "citing"}
    assert [p["role"] for p in net["papers"]][:2] == ["saved", "saved"]  # saved papers first
    assert {n["type"] for n in net["nodes"]} == {"paper", "researcher", "journal", "institution"}

    assert edges(net, "cites") == {("W1", "W10"), ("W1", "W11"), ("W1", "W2"), ("W2", "W10"), ("W10", "W11"), ("W30", "W1")}
    assert edges(net, "co_authored_with") == {("A1", "A2"), ("A2", "A3")}
    assert ("A1", "W30") in edges(net, "author_of")  # a saved paper's author who also wrote a citing paper
    assert edges(net, "affiliated_with") == {("A1", "I1"), ("A2", "I1"), ("A3", "I2")}
    assert ("W1", "S1") in edges(net, "published_in") and ("W2", "S2") in edges(net, "published_in")
    related = [e for e in net["edges"] if e["type"] == "related_to"]
    assert {frozenset((e["source"], e["target"])) for e in related} == {frozenset(("W1", "W20")), frozenset(("W2", "W20")), frozenset(("W1", "W2"))}
    assert len(related) == 3  # one edge per pair

    w1 = next(p for p in net["papers"] if p["id"] == "W1")
    assert w1["entry_id"] and w1["cited_by_in_network"] == ["W30"] and set(w1["cites_in_network"]) == {"W10", "W11", "W2"}
    assert (w1["volume"], w1["issue"], w1["pages"]) == ("12", "3", "100-110")
    assert {"citing_id": "W30", "citing_title": "Follow-up study", "citing_year": 2023, "cited_id": "W1", "cited_title": "Yoga trial"} in net["citations"]
    bo = next(r for r in net["researchers"] if r["id"] == "A2")
    assert set(bo["papers_in_network"]) == {"W1", "W2"} and set(bo["coauthors_in_network"]) == {"A1", "A3"} and bo["institutions"] == ["Oxford"]
    assert [u["title"] for u in net["unresolved"]] == ["Unknown paper"]
    assert route.call_count == 4  # by DOI, by PubMed id, references + related in one batch, citing
    sent = dict(route.calls[0].request.url.params)
    assert "mailto" not in sent and "api_key" not in sent  # nothing identifying is sent unless configured
    assert "select" in sent  # only the fields used are requested


def test_the_network_is_cached_until_the_project_changes_or_a_refresh(env):
    c, who, pid, route, _ = env
    first = c.get(f"/projects/{pid}/network", headers=who).json()
    calls = route.call_count
    assert c.get(f"/projects/{pid}/network", headers=who).json() == first and route.call_count == calls  # from the cache

    c.get(f"/projects/{pid}/network?refresh=true", headers=who)
    assert route.call_count > calls
    calls = route.call_count
    c.post(f"/projects/{pid}/papers", json={"paper": saved("d", sid="999", title="New").model_dump(mode="json")}, headers=who)
    c.get(f"/projects/{pid}/network", headers=who)
    assert route.call_count > calls  # a new saved paper means a rebuild


def test_an_openalex_limit_gives_an_explained_unavailable_network_that_is_not_cached(env):
    c, who, pid, route, mock = env
    route.mock(side_effect=lambda request: httpx.Response(429, json={"error": "limit"}))
    net = c.get(f"/projects/{pid}/network", headers=who).json()
    assert net["status"] == "unavailable" and "daily allowance" in net["reasons"][0] and net["nodes"] == []
    route.mock(side_effect=openalex)
    assert c.get(f"/projects/{pid}/network", headers=who).json()["status"] == "built"  # the failure was not remembered


def test_an_empty_project_and_unfindable_papers_are_explained(env):
    c, who, _, _, _ = env
    empty = c.post("/projects", json={"name": "Empty"}, headers=who).json()["id"]
    assert c.get(f"/projects/{empty}/network", headers=who).json()["status"] == "empty"
    c.post(f"/projects/{empty}/papers", json={"paper": PAPERS[2].model_dump(mode="json")}, headers=who)
    net = c.get(f"/projects/{empty}/network", headers=who).json()
    assert net["status"] == "empty" and "None of the saved papers could be found" in net["reasons"][0] and len(net["unresolved"]) == 1


def test_a_researcher_profile_combines_openalex_and_the_project(env):
    c, who, pid, _, _ = env
    profile = c.get(f"/projects/{pid}/network/researchers/A2", headers=who).json()
    assert profile["name"] == "Bo Chen" and profile["h_index"] == 15 and profile["works_count"] == 42
    assert profile["institutions"] == [{"name": "Oxford", "country": "GB"}]
    assert {a["name"] for a in profile["coauthors_in_project"]} == {"Ann Lee", "Cy Diaz"}
    assert set(profile["papers_in_project"]) == {"W1", "W2"} and [w["id"] for w in profile["top_works"]] == ["W1", "W2"]
    assert c.get(f"/projects/{pid}/network/researchers/A999", headers=who).status_code == 404


def test_the_network_belongs_to_the_projects_owner(env):
    c, _, pid, _, _ = env
    other = c.post("/auth/register", json={"email": "o@example.edu", "password": "long enough password"}).json()["token"]
    assert c.get(f"/projects/{pid}/network", headers={"Authorization": f"Bearer {other}"}).status_code == 404
    assert c.get(f"/projects/{pid}/network").status_code == 401


def test_contact_and_key_are_sent_only_when_configured_and_the_key_never_leaks(settings):
    sent = []

    def capture(request):
        sent.append(dict(request.url.params))
        return httpx.Response(500)

    cfg = settings.model_copy(update={"openalex_mailto": "lab@example.edu", "openalex_api_key": SecretStr("oa-secret-123")})
    with respx.mock() as mock:
        mock.get(url__startswith=OA).mock(side_effect=capture)
        with TestClient(create_app(cfg)) as c:
            token = c.post("/auth/register", json={"email": "k@example.edu", "password": "long enough password"}).json()["token"]
            who = {"Authorization": f"Bearer {token}"}
            pid = c.post("/projects", json={"name": "K"}, headers=who).json()["id"]
            c.post(f"/projects/{pid}/papers", json={"paper": PAPERS[0].model_dump(mode="json")}, headers=who)
            response = c.get(f"/projects/{pid}/network", headers=who)
    assert sent and sent[0]["mailto"] == "lab@example.edu" and sent[0]["api_key"] == "oa-secret-123"
    assert response.json()["status"] == "unavailable" and "oa-secret-123" not in response.text
