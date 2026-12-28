"""A cited answer to the research question, built from the retrieved papers only.

The answer is a list of CLAIMS, not free prose, so every sentence can be checked:

1. Every claim cites at least one paper, and for each cited paper gives the exact text (`SourceSpan`) that
   supports it. The code found that text in the paper itself; the model never supplies offsets or paper ids.
2. A claim can only cite papers listed in `papers_considered` (the retrieved papers that were sent to the
   model). Validators enforce this, so a citation to a paper that was not retrieved cannot exist.
3. `kind` says what sort of claim it is (spec section 2):
     direct     - one paper reports it;
     synthesis  - a conclusion that combines two or more papers (so it must cite at least two);
     inference  - an interpretation of the evidence, not an established fact.
4. `evidence_level` is set by the CODE from the rule-based study design of the cited papers (never by the model),
   so a reader can tell a meta-analysis from a single uncontrolled study.
5. "insufficient_evidence" is a normal, honest answer: it is preferred to a confident unsupported one.
   "unavailable" means the AI service failed, so no checked answer exists. In both cases `reasons` (written by the
   code, never by the model) says why.

What these rules can NOT guarantee: that a quote supports the claim's meaning. A second model pass checks that
(`verification`), and the remaining error rate is measured by hand in evaluation/SYNTHESIS_RESULTS.md.
"""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.evidence import SourceSpan

ClaimKind = Literal["direct", "synthesis", "inference"]
# In comparisons, what a claim is about (set by the code from the part of the answer it came from, never by the model).
ClaimTopic = Literal["difference", "gap", "real-world implication", "academic implication"]
# Strongest first. Assigned from the rule-based StudyDesign of each cited paper.
EvidenceLevel = Literal["systematic review or meta-analysis", "randomized trial", "other review", "other study", "study protocol", "not stated"]
EVIDENCE_LEVELS: tuple[str, ...] = EvidenceLevel.__args__


class ClaimSource(BaseModel):
    """One cited paper and the exact text from it that supports the claim."""

    paper_id: str = Field(min_length=1)  # a retrieved Paper.id
    quote: SourceSpan
    study_design: str | None = None  # the rule-based design of that paper, if the rules found one


class Claim(BaseModel):
    text: str = Field(min_length=1)
    kind: ClaimKind
    sources: list[ClaimSource] = Field(min_length=1)  # no claim without a citation
    evidence_level: EvidenceLevel = "not stated"  # the strongest design among the cited papers
    topic: ClaimTopic | None = None  # comparisons only

    @property
    def paper_ids(self) -> list[str]:
        return list(dict.fromkeys(source.paper_id for source in self.sources))  # unique, in citation order

    @model_validator(mode="after")
    def _synthesis_combines_papers(self) -> "Claim":
        if self.kind == "synthesis" and len(self.paper_ids) < 2:
            raise ValueError("a synthesis claim must cite at least two papers")
        return self


class Synthesis(BaseModel):
    status: Literal["answered", "insufficient_evidence", "unavailable"]
    claims: list[Claim] = Field(default_factory=list)
    # The retrieved papers the model was shown, best-ranked first: the ONLY papers a claim may cite.
    papers_considered: list[str] = Field(default_factory=list)
    rejected_claims: int = Field(default=0, ge=0)  # claims the model wrote that failed a check (dropped)
    # Written by the code, never by the model: why the answer is insufficient or unavailable, or caveats on an answer.
    reasons: list[str] = Field(default_factory=list)
    note: str | None = None  # the first reason (kept for clients written before `reasons` existed)
    # How the claims were checked: "code" (citations, quotes, numbers) or "code+model" (plus a second model pass on meaning).
    verification: Literal["code", "code+model"] = "code"
    generator: str = Field(min_length=1)  # e.g. "llm:<model id>"

    @model_validator(mode="after")
    def _citations_are_retrieved_papers(self) -> "Synthesis":
        allowed = set(self.papers_considered)
        for claim in self.claims:
            unknown = [pid for pid in claim.paper_ids if pid not in allowed]
            if unknown:
                raise ValueError(f"a claim cites papers that were not considered: {unknown}")
        if self.status == "answered" and not self.claims:
            raise ValueError("an answered synthesis must contain at least one claim")
        if self.status == "unavailable" and self.claims:
            raise ValueError("an unavailable synthesis cannot contain claims")
        if self.status != "answered" and not self.reasons:
            raise ValueError("an insufficient or unavailable synthesis must say why")
        return self
