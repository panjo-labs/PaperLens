"""Compare 2-4 papers: a side-by-side table and the authors' own stated gaps (code), plus a checked analysis (model).

Nothing here searches: the papers arrive in the request, as POST /research returned them.
"""

import asyncio
import logging
import re
from collections.abc import Sequence

from app.llm.base import LLMError
from app.schemas.comparison import Cell, ComparisonRequest, ComparisonResponse, ComparisonRow, StatedGap
from app.schemas.evidence import Evidence, FieldStatus, SourceSpan
from app.schemas.paper import Paper
from app.schemas.research import ProviderStatus
from app.services.evidence.rule_based import RuleBasedEvidenceExtractor
from app.services.evidence.sections import split_sentences
from app.services.synthesis import EvidenceSynthesizer, unavailable_synthesis

logger = logging.getLogger(__name__)

ANALYSIS_STATUS_KEY = "analysis"
DEFAULT_TASK = "Compare these papers: which differences could explain their results, and which questions do they leave open?"

# The authors' own words. A sentence counts as a call for further research only if it names more research AND a need.
_MORE_RESEARCH = re.compile(r"\b(?:future|further|more|additional|larger)\b[^.;]{0,60}?\b(?:research|stud(?:y|ies)|trials?|investigations?|work)\b", re.IGNORECASE)
_NEED = re.compile(r"\b(?:needed|required|warranted|necessary|should|recommended|need)\b", re.IGNORECASE)
_UNCERTAIN = re.compile(
    r"\b(?:remains?|is\s+still|are\s+still)\s+(?:largely\s+)?(?:unclear|unknown|uncertain|controversial|inconclusive|to\s+be\s+(?:determined|established))\b"
    r"|\b(?:is|are)\s+(?:currently\s+)?(?:unclear|unknown|uncertain|lacking|scarce)\b"
    r"|\b(?:little|limited|few|no)\s+(?:previous\s+|prior\s+|published\s+)?(?:research|studies|evidence|data)\s+(?:has|have|is|are|exist|exists|on|about|regarding)\b",
    re.IGNORECASE,
)


def _first_quote(field) -> SourceSpan | None:
    return field.sources[0] if field.sources else None


# "for 12 weeks", "6-month follow-up", "followed up for two years": how long a study ran or followed people up.
_DURATION = re.compile(
    r"\b(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|twelve|eighteen|twenty-four)[- ](?:day|week|month|year)s?\b"
    r"(?:[- ](?:long|follow-up|follow up|intervention|programme|program|period|treatment))?",
    re.IGNORECASE,
)
_DURATION_CONTEXT = re.compile(r"\b(?:follow(?:ed)?[- ]?up|for|over|lasting|lasted|during|after|duration|period|programme|program|intervention|treatment)\b", re.IGNORECASE)
_GROUPS = {"study design": "parameters", "population": "parameters", "sample size": "parameters", "intervention": "parameters",
           "comparator": "parameters", "outcomes": "parameters", "follow-up": "parameters", "quantitative results": "results",
           "qualitative findings": "results", "limitations": "limitations"}


def _duration_cell(paper: Paper) -> Cell:
    """Durations stated in the abstract's methods or results ("12 weeks", "6-month follow-up"), each with its sentence."""
    values: list[str] = []
    quotes: list[SourceSpan] = []
    for sentence in split_sentences(paper.abstract or ""):
        if (sentence.section or "").upper().startswith(("BACKGROUND", "INTRODUCTION", "OBJECTIVE", "AIM", "PURPOSE", "CONCLUSION")):
            continue
        found = [m.group(0) for m in _DURATION.finditer(sentence.text)]
        if found and _DURATION_CONTEXT.search(sentence.text):
            values += [v for v in found if v.lower() not in (x.lower() for x in values)]
            quotes.append(SourceSpan(origin="abstract", text=sentence.text, section=sentence.section, start=sentence.start, end=sentence.end))
    if not values:
        return Cell()
    return Cell(value="; ".join(values[:4]), status=FieldStatus.STATED, quote=quotes[0], quotes=quotes[:4])


def _results_cell(evidence: Evidence, quantitative: bool) -> Cell:
    """Result and conclusion sentences, split by whether they report numbers (statistics are copied, never computed)."""
    if quantitative:
        items = [f for f in evidence.findings.items if f.statistics]
    else:  # a sentence with numbers but no statistics is usually a count ("15 RCTs were retrieved"), not a finding
        items = [f for f in evidence.findings.items if not f.statistics and not re.search(r"\d", f.source.text)]
    if not items:
        return Cell()
    quotes = [f.source for f in items[:4]]
    value = " | ".join(f.source.text for f in items[:4])
    return Cell(value=value, status=FieldStatus.STATED, quote=quotes[0], quotes=quotes)


def _cell(evidence: Evidence, dimension: str) -> Cell:
    """One table cell from the rule-based evidence (text as extracted; never interpreted)."""
    field = {"study design": evidence.study_design, "population": evidence.population, "sample size": evidence.sample_size,
             "intervention": evidence.intervention, "comparator": evidence.comparator, "outcomes": evidence.outcomes,
             "limitations": evidence.limitations}[dimension]
    if field.status is FieldStatus.UNAVAILABLE:
        return Cell()
    if dimension == "sample size":
        parts = [f"{field.participants} participants" if field.participants else "", f"{field.studies} studies" if field.studies else ""]
        value = "; ".join(p for p in parts if p)
    elif dimension in ("outcomes", "limitations"):
        value = "; ".join(field.values)
    else:
        value = field.value
    quote = _first_quote(field)
    return Cell(value=value, status=field.status, quote=quote, quotes=[quote] if quote else [])


def build_table(papers: Sequence[Paper], evidence: dict[str, Evidence]) -> list[ComparisonRow]:
    rows = []
    for dimension in _GROUPS:
        if dimension == "follow-up":
            cells = {p.id: _duration_cell(p) for p in papers}
        elif dimension in ("quantitative results", "qualitative findings"):
            cells = {p.id: _results_cell(evidence[p.id], dimension == "quantitative results") for p in papers}
        else:
            cells = {p.id: _cell(evidence[p.id], dimension) for p in papers}
        values = [c.value for c in cells.values()]
        known = all(v is not None for v in values)
        # Only exact text equality is judged, only when every value is known, and never for results or limitations (whole
        # sentences, which differ by nature).
        judged = known and _GROUPS[dimension] == "parameters"
        differs = len({" ".join(v.lower().split()) for v in values}) > 1 if judged else None
        rows.append(ComparisonRow(dimension=dimension, group=_GROUPS[dimension], cells=cells, differs=differs))
    return rows


def stated_gaps(papers: Sequence[Paper], evidence: dict[str, Evidence]) -> list[StatedGap]:
    """Limitations, calls for further research and stated uncertainties, in the authors' own (quoted) words."""
    gaps: list[StatedGap] = []
    for paper in papers:
        seen: set[int] = set()
        for span in evidence[paper.id].limitations.sources:
            if span.origin == "abstract" and span.start is not None:
                seen.add(span.start)
                gaps.append(StatedGap(paper_id=paper.id, kind="limitation", quote=span))
        for sentence in split_sentences(paper.abstract or ""):
            if any(sentence.start <= start < sentence.end for start in seen):
                continue  # already listed as a limitation
            kind = None
            if _MORE_RESEARCH.search(sentence.text) and _NEED.search(sentence.text):
                kind = "future research"
            elif _UNCERTAIN.search(sentence.text):
                kind = "uncertainty"
            if kind:
                span = SourceSpan(origin="abstract", text=sentence.text, section=sentence.section, start=sentence.start, end=sentence.end)
                gaps.append(StatedGap(paper_id=paper.id, kind=kind, quote=span))
    return gaps


class ComparisonService:
    def __init__(self, extractor: RuleBasedEvidenceExtractor, analyst: EvidenceSynthesizer | None = None, time_budget: float | None = None) -> None:
        self._extractor = extractor
        self._analyst = analyst  # an EvidenceSynthesizer in "compare" mode, or None (no model configured)
        self._budget = time_budget

    async def compare(self, request: ComparisonRequest) -> ComparisonResponse:
        papers = request.papers
        evidence = {p.id: self._extractor.extract_sync(p) for p in papers}
        response = ComparisonResponse(papers=[p.id for p in papers], evidence=evidence, table=build_table(papers, evidence),
                                      stated_gaps=stated_gaps(papers, evidence))
        if self._analyst is None:
            return response

        task = DEFAULT_TASK + (f" Research context: {request.question}" if request.question else "")
        try:
            analysis = await asyncio.wait_for(self._analyst.synthesize(task, papers, evidence), timeout=self._budget)
        except asyncio.TimeoutError:
            kind = "timeout"
        except LLMError as exc:
            kind = exc.kind
        except Exception:
            logger.exception("Unexpected error in the comparison analysis")
            kind = "unexpected error"
        else:
            status = ProviderStatus(status="ok", paper_count=len(analysis.papers_considered))
            return response.model_copy(update={"analysis": analysis, "provider_status": {ANALYSIS_STATUS_KEY: status}})
        logger.warning("comparison analysis failed (%s)", kind)
        analysis = unavailable_synthesis(kind, self._analyst.name, "The side-by-side table and the authors' stated gaps are still complete.")
        status = ProviderStatus(status="error", error=f"analysis failed ({kind}); the table and stated gaps are unaffected")
        return response.model_copy(update={"analysis": analysis, "provider_status": {ANALYSIS_STATUS_KEY: status}})
