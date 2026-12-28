"""The research network of a project: papers, researchers, journals and institutions, and how they connect.

Built from OpenAlex around the project's saved papers. One response serves all three views of the network tab:
  Papers       `papers` (a list with details for the inspector)
  Graph        `nodes` + `edges`
  Researchers  `researchers` (people in the network) and GET .../researchers/{id} for a full profile
Ids are OpenAlex ids: W... papers, A... researchers, S... journals (sources), I... institutions.
"""

from typing import Literal

from pydantic import BaseModel, Field

NodeType = Literal["paper", "researcher", "journal", "institution"]
EdgeType = Literal["author_of", "cites", "co_authored_with", "published_in", "affiliated_with", "related_to"]
PaperRole = Literal["saved", "reference", "citing", "related"]  # saved = in the project; others = found around it


class NetworkNode(BaseModel):
    id: str
    type: NodeType
    label: str
    role: PaperRole | None = None  # papers only
    year: int | None = None  # papers only
    cited_by_count: int | None = None  # papers and researchers (in the whole of OpenAlex)
    country: str | None = None  # institutions only
    url: str | None = None  # a page to open: the DOI, ORCID or OpenAlex record


class NetworkEdge(BaseModel):
    source: str
    target: str
    type: EdgeType  # cites: source paper cites target; author_of: researcher -> paper; published_in: paper -> journal; ...
    weight: int = 1  # co_authored_with: papers shared in this network


class AuthorRef(BaseModel):
    id: str
    name: str


class NetworkPaper(BaseModel):
    id: str
    title: str
    year: int | None = None
    doi: str | None = None
    journal: str | None = None
    authors: list[AuthorRef] = Field(default_factory=list)
    cited_by_count: int = 0
    role: PaperRole
    entry_id: int | None = None  # the saved-paper entry, for papers in the project
    cites_in_network: list[str] = Field(default_factory=list)  # papers in this network it cites
    cited_by_in_network: list[str] = Field(default_factory=list)  # papers in this network that cite it
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None


class NetworkResearcher(BaseModel):
    id: str
    name: str
    orcid: str | None = None
    institutions: list[str] = Field(default_factory=list)
    papers_in_network: list[str] = Field(default_factory=list)
    coauthors_in_network: list[str] = Field(default_factory=list)


class CitationInstance(BaseModel):
    """One "cites" link, written out for the text view."""

    citing_id: str
    citing_title: str
    citing_year: int | None = None
    cited_id: str
    cited_title: str


class Unresolved(BaseModel):
    entry_id: int
    title: str
    reason: str


class ProjectNetwork(BaseModel):
    project_id: int
    status: Literal["built", "empty", "unavailable"]
    reasons: list[str] = Field(default_factory=list)  # written by the code: why it is empty/unavailable, or what is left out
    built_at: str | None = None
    source: str = "OpenAlex (openalex.org, CC0)"
    nodes: list[NetworkNode] = Field(default_factory=list)
    edges: list[NetworkEdge] = Field(default_factory=list)
    papers: list[NetworkPaper] = Field(default_factory=list)
    researchers: list[NetworkResearcher] = Field(default_factory=list)
    citations: list[CitationInstance] = Field(default_factory=list)
    unresolved: list[Unresolved] = Field(default_factory=list)  # saved papers OpenAlex could not match


class Institution(BaseModel):
    name: str
    country: str | None = None


class ResearcherProfile(BaseModel):
    id: str
    name: str
    orcid: str | None = None
    works_count: int = 0
    cited_by_count: int = 0
    h_index: int | None = None
    institutions: list[Institution] = Field(default_factory=list)
    top_works: list[NetworkPaper] = Field(default_factory=list)  # their most-cited works in OpenAlex
    coauthors_in_project: list[AuthorRef] = Field(default_factory=list)
    papers_in_project: list[str] = Field(default_factory=list)
