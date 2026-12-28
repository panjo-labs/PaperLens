"""Builds a project's evidence map from its saved papers (code only; see app/schemas/evidence_map.py)."""

from app.schemas.evidence_map import Coverage, CoverageValue, EvidenceMap, MapGap, MapRow
from app.schemas.comparison import Cell
from app.services.comparison import build_table, stated_gaps
from app.services.evidence.rule_based import RuleBasedEvidenceExtractor
from app.services.synthesis import evidence_level
from app.services.workspace import WorkspaceService

DIMENSIONS = ["study design", "evidence level", "population", "intervention", "comparator", "outcomes", "sample size", "follow-up"]


def _norm(value: str) -> str:
    return " ".join(value.lower().split())


class EvidenceMapService:
    def __init__(self, workspace: WorkspaceService) -> None:
        self.workspace = workspace
        self.extractor = RuleBasedEvidenceExtractor()

    def build(self, user_id: int, project_id: int) -> EvidenceMap:
        entries = self.workspace.papers_for_citation(user_id, project_id)  # NotFound if not yours
        papers = [e.paper for e in entries]
        evidence = {p.id: self.extractor.extract_sync(p) for p in papers}
        table = {row.dimension: row for row in build_table(papers, evidence)} if papers else {}

        rows = []
        for entry in entries:
            pid = entry.paper.id
            cells = {d: table[d].cells[pid] for d in DIMENSIONS if d in table}
            design = cells["study design"].value
            cells["evidence level"] = Cell(value=evidence_level(design), status=cells["study design"].status,
                                           quote=cells["study design"].quote, quotes=cells["study design"].quotes) if design else Cell()
            rows.append(MapRow(entry_id=entry.id, paper_id=pid, title=entry.paper.title, year=(entry.paper.publication_date or "")[:4] or None,
                               has_abstract=bool(entry.paper.abstract and entry.paper.abstract.strip()), cells={d: cells[d] for d in DIMENSIONS}))

        coverage = []
        for dimension in DIMENSIONS:
            groups: dict[str, tuple[str, list[int]]] = {}
            not_found = []
            for row in rows:
                value = row.cells[dimension].value
                if not value:
                    not_found.append(row.entry_id)
                    continue
                # Outcomes are listed one by one, so a map can show which papers measured each outcome.
                for part in value.split("; ") if dimension == "outcomes" else [value]:
                    shown, ids = groups.setdefault(_norm(part), (part, []))
                    if row.entry_id not in ids:
                        ids.append(row.entry_id)
            values = sorted((CoverageValue(value=shown, entry_ids=ids) for shown, ids in groups.values()), key=lambda v: (-len(v.entry_ids), v.value.lower()))
            coverage.append(Coverage(dimension=dimension, values=values, not_found=not_found))

        by_paper = {e.paper.id: e.id for e in entries}
        gaps = [MapGap(entry_id=by_paper[g.paper_id], kind=g.kind, text=g.quote.text, start=g.quote.start, end=g.quote.end)
                for g in stated_gaps(papers, evidence)] if papers else []

        notes = ["Built by code from each paper's abstract; no AI is involved and nothing is inferred.",
                 "\"Not found\" means the abstract does not state it, not that the study did not do it. Check the full text before calling it a gap.",
                 "Values are grouped only when their wording matches exactly, so similar populations or outcomes may appear separately."]
        if not entries:
            notes.insert(0, "This project has no saved papers yet.")
        elif not any(r.has_abstract for r in rows):
            notes.insert(0, "None of the saved papers has an abstract, so nothing could be mapped.")
        return EvidenceMap(project_id=project_id, dimensions=DIMENSIONS, rows=rows, coverage=coverage, stated_gaps=gaps, notes=notes)
