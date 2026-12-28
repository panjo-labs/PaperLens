"""Comparing 2-4 papers the user chose: a side-by-side table, the gaps their authors state, and a checked analysis.

What comes from where:
  table         CODE, from the rule-based evidence of each paper: parameters (design, population, sample, intervention,
                comparator, outcome measures, follow-up), results (sentences with statistics, and findings or conclusions
                without numbers) and limitations; every value with the sentence(s) it came from. A cell that is "unavailable" means the rules did not
                find it, not that the paper lacks it, so `differs` is None unless every paper's value is known.
  stated_gaps   CODE: sentences in which the authors themselves name a limitation, call for further research, or say
                something remains unclear. Quoted verbatim, never paraphrased.
  analysis      the MODEL, checked like a cited answer (synthesis.py + verification.py). Each claim has a `topic`:
                "difference" (a difference or similarity that could explain the results), "gap" (a POSSIBLE gap about these
                papers only), or "real-world implication" / "academic implication" (an interpretation of ONE paper, worded as a
                possibility and quoting the finding it rests on).
"""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.evidence import Evidence, FieldStatus, SourceSpan
from app.schemas.paper import Paper
from app.schemas.research import ProviderStatus
from app.schemas.synthesis import Synthesis

MAX_COMPARED = 4


class ComparisonRequest(BaseModel):
    """The papers to compare, as returned by POST /research (sent back whole, so nothing has to be fetched again)."""

    papers: list[Paper] = Field(min_length=2, max_length=MAX_COMPARED)
    question: str | None = Field(default=None, max_length=1000)  # optional research context

    model_config = {"str_strip_whitespace": True}

    @model_validator(mode="after")
    def _papers_are_distinct(self) -> "ComparisonRequest":
        if len({p.id for p in self.papers}) != len(self.papers):
            raise ValueError("each paper may be compared only once")
        return self


class Cell(BaseModel):
    value: str | None = None  # the paper's value as text, or None when the rules did not find it
    status: FieldStatus = FieldStatus.UNAVAILABLE
    quote: SourceSpan | None = None  # the text the value came from (the first one, when there are several)
    quotes: list[SourceSpan] = Field(default_factory=list)  # every sentence behind the value (results rows can have several)


Dimension = Literal["study design", "population", "sample size", "intervention", "comparator", "outcomes", "follow-up",
                    "quantitative results", "qualitative findings", "limitations"]


class ComparisonRow(BaseModel):
    dimension: Dimension
    group: Literal["parameters", "results", "limitations"]  # how a table may section its rows
    cells: dict[str, Cell]  # keyed by Paper.id, in the order the papers were given
    differs: bool | None = None  # None when at least one value is unknown: "not found" is never treated as a difference


class StatedGap(BaseModel):
    paper_id: str
    kind: Literal["limitation", "future research", "uncertainty"]
    quote: SourceSpan  # the authors' own words


class ComparisonResponse(BaseModel):
    papers: list[str]  # the compared paper ids, in order
    evidence: dict[str, Evidence]
    table: list[ComparisonRow]
    stated_gaps: list[StatedGap]
    analysis: Synthesis | None = None  # None when no model is configured
    provider_status: dict[str, ProviderStatus] = Field(default_factory=dict)  # "analysis" when the model stage ran
