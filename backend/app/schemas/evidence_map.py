"""The evidence map of a project: what its saved papers studied, side by side, so the researcher can see gaps themselves.

Built by code from each paper's abstract (rule-based evidence), never by a model, so nothing in it is invented:
  rows         one per saved paper: design, population, intervention, comparator, outcomes, sample size, follow-up, each
               value with the sentence it came from;
  coverage     per dimension, each distinct value and which papers have it; plus the papers where no value was found;
  stated_gaps  limitations, calls for further research and stated uncertainties, in the authors' own (quoted) words.
A value that was not found means "not found in the abstract", never "the study did not do it".
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.comparison import Cell

MapDimension = Literal["study design", "evidence level", "population", "intervention", "comparator", "outcomes", "sample size", "follow-up"]


class MapRow(BaseModel):
    entry_id: int
    paper_id: str
    title: str
    year: str | None = None
    has_abstract: bool
    cells: dict[str, Cell]  # keyed by dimension


class CoverageValue(BaseModel):
    value: str
    entry_ids: list[int]


class Coverage(BaseModel):
    dimension: MapDimension
    values: list[CoverageValue]  # most common first
    not_found: list[int] = Field(default_factory=list)  # papers whose abstract did not state it (or have no abstract)


class MapGap(BaseModel):
    entry_id: int
    kind: Literal["limitation", "future research", "uncertainty"]
    text: str  # the authors' sentence, verbatim
    start: int  # character offsets in that paper's abstract
    end: int


class EvidenceMap(BaseModel):
    project_id: int
    dimensions: list[MapDimension]
    rows: list[MapRow]
    coverage: list[Coverage]
    stated_gaps: list[MapGap]
    notes: list[str]
