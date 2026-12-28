"""Builds a project's research network from OpenAlex, and caches it.

Steps (about five OpenAlex requests for a typical project):
  1. find the project's saved papers in OpenAlex, by DOI and then by PubMed id;
  2. add, around them, the papers they cite most often, the most-cited papers that cite them, and OpenAlex's related works;
  3. connect everything: who wrote what, who cites whom, who wrote together, where it was published, where authors work.
Researchers and institutions are taken from the SAVED papers only, so the graph stays readable; a saved paper's author who
also wrote a paper found around it is linked to that paper too.
"""

import asyncio
import json
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone

from app.providers.base import ProviderError
from app.providers.openalex import OpenAlexClient, short_id
from app.schemas.network import (
    AuthorRef,
    CitationInstance,
    Institution,
    NetworkEdge,
    NetworkNode,
    NetworkPaper,
    NetworkResearcher,
    ProjectNetwork,
    ResearcherProfile,
    Unresolved,
)
from app.schemas.workspace import SavedPaper
from app.services.workspace import NotFound, WorkspaceService
from app.storage.database import Database, now

logger = logging.getLogger(__name__)

MAX_SEEDS = 25  # saved papers taken into the network
MAX_REFERENCES = 40  # most-cited-by-the-project references added
MAX_CITING = 30  # most-cited papers that cite the project's papers
MAX_RELATED = 20


def _year(work: dict) -> int | None:
    return work.get("publication_year")


def _title(work: dict) -> str:
    return work.get("title") or "(untitled)"


def _doi(work: dict) -> str | None:
    doi = work.get("doi")
    return doi.replace("https://doi.org/", "") if doi else None


def _pmid(work: dict) -> str | None:
    pmid = (work.get("ids") or {}).get("pmid")
    return pmid.rstrip("/").rsplit("/", 1)[-1] if pmid else None


def _source(work: dict) -> dict:
    return (work.get("primary_location") or {}).get("source") or {}


def _paper(work: dict, role: str, entry_id: int | None = None) -> NetworkPaper:
    biblio = work.get("biblio") or {}
    first, last = biblio.get("first_page"), biblio.get("last_page")
    authors = [AuthorRef(id=short_id(a["author"]["id"]), name=a["author"].get("display_name") or "?")
               for a in work.get("authorships", []) if (a.get("author") or {}).get("id")]
    return NetworkPaper(id=short_id(work["id"]), title=_title(work), year=_year(work), doi=_doi(work), journal=_source(work).get("display_name"),
                        authors=authors, cited_by_count=work.get("cited_by_count") or 0, role=role, entry_id=entry_id,
                        volume=biblio.get("volume"), issue=biblio.get("issue"), pages=f"{first}-{last}" if first and last and first != last else first)


def _unavailable_reason(exc: ProviderError) -> str:
    if exc.status == 429:
        return ("OpenAlex's free daily allowance has been used up, so the network cannot be built now. It resets daily (midnight UTC); "
                "an OPENALEX_API_KEY raises the allowance.")
    return "OpenAlex could not be reached, so the network cannot be built now. Please try again later."


class NetworkService:
    def __init__(self, db: Database, workspace: WorkspaceService, openalex: OpenAlexClient, cache_days: float = 7.0) -> None:
        self.db, self.workspace, self.openalex, self.cache_days = db, workspace, openalex, cache_days

    # --- cache -------------------------------------------------------------------------------------------------------------

    @staticmethod
    def _signature(saved: list[SavedPaper]) -> str:
        return json.dumps(sorted(e.paper.id for e in saved))

    def _cached(self, project_id: int, signature: str) -> ProjectNetwork | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM network_cache WHERE project_id = ?", (project_id,)).fetchone()
        if row is None or row["signature"] != signature:
            return None
        if datetime.fromisoformat(row["built_at"]) < datetime.now(timezone.utc) - timedelta(days=self.cache_days):
            return None
        return ProjectNetwork.model_validate_json(row["network"])

    def _store(self, project_id: int, signature: str, network: ProjectNetwork) -> None:
        with self.db.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO network_cache (project_id, signature, built_at, network) VALUES (?, ?, ?, ?)",
                         (project_id, signature, network.built_at, network.model_dump_json()))

    # --- the network -------------------------------------------------------------------------------------------------------

    async def network(self, user_id: int, project_id: int, refresh: bool = False) -> ProjectNetwork:
        saved = await asyncio.to_thread(self.workspace.papers_for_citation, user_id, project_id)  # NotFound if not yours
        if not saved:
            return ProjectNetwork(project_id=project_id, status="empty", reasons=["This project has no saved papers yet. Save papers from a search to see their network."])
        signature = self._signature(saved)
        if not refresh and (cached := await asyncio.to_thread(self._cached, project_id, signature)):
            return cached
        try:
            network = await self._build(project_id, saved)
        except ProviderError as exc:
            logger.warning("network build failed: %s", exc.message)
            return ProjectNetwork(project_id=project_id, status="unavailable", reasons=[_unavailable_reason(exc)])
        if network.status == "built":
            await asyncio.to_thread(self._store, project_id, signature, network)
        return network

    async def _resolve(self, saved: list[SavedPaper]) -> tuple[dict[str, tuple[dict, SavedPaper]], list[Unresolved]]:
        """Saved papers -> OpenAlex works, by DOI first, then by PubMed id."""
        by_doi = {e.paper.doi.lower(): e for e in saved if e.paper.doi}
        found: dict[str, tuple[dict, SavedPaper]] = {}
        for work in await self.openalex.works_by_doi(list(by_doi)):
            entry = by_doi.get((_doi(work) or "").lower())
            if entry:
                found[short_id(work["id"])] = (work, entry)
        matched = {e.id for _, e in found.values()}
        by_pmid = {}
        for e in saved:
            if e.id in matched:
                continue
            pmid = next((sid.split(":", 1)[1] for sid in e.paper.source_ids if sid.startswith("pubmed:")), None)
            if pmid:
                by_pmid[pmid] = e
        for work in await self.openalex.works_by_pmid(list(by_pmid)):
            entry = by_pmid.get(_pmid(work) or "")
            if entry:
                found[short_id(work["id"])] = (work, entry)
        matched = {e.id for _, e in found.values()}
        unresolved = [Unresolved(entry_id=e.id, title=e.paper.title, reason="not found in OpenAlex by DOI or PubMed id") for e in saved if e.id not in matched]
        return found, unresolved

    async def _build(self, project_id: int, saved: list[SavedPaper]) -> ProjectNetwork:
        resolved, unresolved = await self._resolve(saved[:MAX_SEEDS])
        reasons = []
        if len(saved) > MAX_SEEDS:
            reasons.append(f"Only the first {MAX_SEEDS} saved papers are included, to keep the network readable and within OpenAlex's free allowance.")
        if not resolved:
            return ProjectNetwork(project_id=project_id, status="empty", unresolved=unresolved,
                                  reasons=["None of the saved papers could be found in OpenAlex, so there is no network to show."])

        seeds = {wid: work for wid, (work, _) in resolved.items()}
        ref_counts = Counter(short_id(r) for w in seeds.values() for r in w.get("referenced_works", []) if short_id(r) not in seeds)
        rel_counts = Counter(short_id(r) for w in seeds.values() for r in w.get("related_works", []) if short_id(r) not in seeds)
        references = [wid for wid, _ in ref_counts.most_common(MAX_REFERENCES)]
        related = [wid for wid, _ in rel_counts.most_common(MAX_RELATED) if wid not in references]
        fetched = await self.openalex.works_by_id(references + related)
        citing = await self.openalex.citing(list(seeds), MAX_CITING)

        works: dict[str, tuple[dict, str]] = {wid: (w, "saved") for wid, w in seeds.items()}
        for work in fetched:
            wid = short_id(work["id"])
            works.setdefault(wid, (work, "reference" if wid in set(references) else "related"))
        for work in citing:
            works.setdefault(short_id(work["id"]), (work, "citing"))

        # --- papers, journals and citation links -----------------------------------------------------------------------------
        papers = {wid: _paper(w, role, resolved[wid][1].id if wid in resolved else None) for wid, (w, role) in works.items()}
        nodes: dict[str, NetworkNode] = {}
        edges: list[NetworkEdge] = []
        for wid, (work, role) in works.items():
            nodes[wid] = NetworkNode(id=wid, type="paper", label=_title(work), role=role, year=_year(work), cited_by_count=work.get("cited_by_count"),
                                     url=f"https://doi.org/{_doi(work)}" if _doi(work) else work["id"])
            source = _source(work)
            if source.get("id"):
                sid = short_id(source["id"])
                nodes.setdefault(sid, NetworkNode(id=sid, type="journal", label=source.get("display_name") or sid, url=source["id"]))
                edges.append(NetworkEdge(source=wid, target=sid, type="published_in"))
            for ref in work.get("referenced_works", []):
                target = short_id(ref)
                if target in works and target != wid:
                    edges.append(NetworkEdge(source=wid, target=target, type="cites"))
                    papers[wid].cites_in_network.append(target)
                    papers[target].cited_by_in_network.append(wid)
        for wid in seeds:  # OpenAlex's related works are symmetric in spirit: one edge per pair
            for rel in seeds[wid].get("related_works", []):
                other = short_id(rel)
                if other in works and other != wid and not any(e.type == "related_to" and {e.source, e.target} == {wid, other} for e in edges):
                    edges.append(NetworkEdge(source=wid, target=other, type="related_to"))

        # --- researchers and institutions, from the saved papers ------------------------------------------------------------
        researchers: dict[str, NetworkResearcher] = {}
        coauthor_pairs: Counter = Counter()
        for wid, work in seeds.items():
            authors = [a for a in work.get("authorships", []) if (a.get("author") or {}).get("id")]
            for authorship in authors:
                aid = short_id(authorship["author"]["id"])
                person = researchers.setdefault(aid, NetworkResearcher(id=aid, name=authorship["author"].get("display_name") or aid,
                                                                       orcid=authorship["author"].get("orcid")))
                person.papers_in_network.append(wid)
                for inst in authorship.get("institutions", []):
                    if not inst.get("id"):
                        continue
                    iid = short_id(inst["id"])
                    nodes.setdefault(iid, NetworkNode(id=iid, type="institution", label=inst.get("display_name") or iid, country=inst.get("country_code"), url=inst["id"]))
                    if inst.get("display_name") and inst["display_name"] not in person.institutions:
                        person.institutions.append(inst["display_name"])
                        edges.append(NetworkEdge(source=aid, target=iid, type="affiliated_with"))
            ids = sorted({short_id(a["author"]["id"]) for a in authors})
            coauthor_pairs.update((a, b) for i, a in enumerate(ids) for b in ids[i + 1:])
        for wid, (work, role) in works.items():  # a saved paper's author who also wrote a paper found around it
            if role != "saved":
                for a in work.get("authorships", []):
                    aid = short_id((a.get("author") or {}).get("id") or "")
                    if aid in researchers and wid not in researchers[aid].papers_in_network:
                        researchers[aid].papers_in_network.append(wid)
        for person in researchers.values():
            nodes[person.id] = NetworkNode(id=person.id, type="researcher", label=person.name, url=person.orcid or f"https://openalex.org/{person.id}")
            edges += [NetworkEdge(source=person.id, target=wid, type="author_of") for wid in person.papers_in_network]
        for (a, b), shared in coauthor_pairs.items():
            edges.append(NetworkEdge(source=a, target=b, type="co_authored_with", weight=shared))
            researchers[a].coauthors_in_network.append(b)
            researchers[b].coauthors_in_network.append(a)

        citations = [CitationInstance(citing_id=e.source, citing_title=papers[e.source].title, citing_year=papers[e.source].year,
                                      cited_id=e.target, cited_title=papers[e.target].title) for e in edges if e.type == "cites"]
        reasons.append(f"Built from OpenAlex around {len(seeds)} saved papers: {sum(1 for _, r in works.values() if r == 'reference')} references, "
                       f"{sum(1 for _, r in works.values() if r == 'citing')} citing papers, {sum(1 for _, r in works.values() if r == 'related')} related works. "
                       "Author names are matched by OpenAlex and can occasionally merge or split people.")
        order = {"saved": 0, "reference": 1, "citing": 2, "related": 3}
        return ProjectNetwork(project_id=project_id, status="built", reasons=reasons, built_at=now(), nodes=list(nodes.values()), edges=edges,
                              papers=sorted(papers.values(), key=lambda p: (order[p.role], -p.cited_by_count)),
                              researchers=sorted(researchers.values(), key=lambda r: -len(r.papers_in_network)),
                              citations=citations, unresolved=unresolved)

    # --- a researcher's profile ---------------------------------------------------------------------------------------------

    async def researcher(self, user_id: int, project_id: int, author_id: str) -> ResearcherProfile:
        network = await self.network(user_id, project_id)  # NotFound if not yours; usually cached
        person = next((r for r in network.researchers if r.id == short_id(author_id)), None)
        if person is None:
            raise NotFound("researcher")
        author, works = await asyncio.gather(self.openalex.author(person.id), self.openalex.works_by_author(person.id, 10))
        names = {r.id: r.name for r in network.researchers}
        stats = author.get("summary_stats") or {}
        return ResearcherProfile(
            id=person.id, name=author.get("display_name") or person.name, orcid=author.get("orcid") or person.orcid,
            works_count=author.get("works_count") or 0, cited_by_count=author.get("cited_by_count") or 0, h_index=stats.get("h_index"),
            institutions=[Institution(name=i.get("display_name") or "?", country=i.get("country_code")) for i in author.get("last_known_institutions") or []],
            top_works=[_paper(w, "related") for w in works],
            coauthors_in_project=[AuthorRef(id=c, name=names.get(c, c)) for c in dict.fromkeys(person.coauthors_in_network)],
            papers_in_project=[p for p in person.papers_in_network if any(x.id == p and x.role == "saved" for x in network.papers)],
        )
