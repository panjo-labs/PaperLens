// How evidence strength and claim kinds are shown. Levels mirror the backend (app/services/synthesis.py evidence_level).

import type { Claim, Evidence, EvidenceLevel } from "./types";

/** Filled circles out of four, from the study design alone. It describes the design, not the paper's quality. */
export const LEVEL_SCORE: Record<EvidenceLevel, number> = {
  "systematic review or meta-analysis": 4,
  "randomized trial": 3,
  "other review": 2,
  "other study": 2,
  "study protocol": 1,
  "not stated": 1,
};

export const LEVEL_LABEL: Record<EvidenceLevel, string> = {
  "systematic review or meta-analysis": "Systematic review or meta-analysis",
  "randomized trial": "Randomized trial",
  "other review": "Other review",
  "other study": "Other study design",
  "study protocol": "Study protocol (no results)",
  "not stated": "Design not found in the abstract",
};

const DESIGN_LEVEL: Record<string, EvidenceLevel> = {
  "systematic review": "systematic review or meta-analysis",
  "meta-analysis": "systematic review or meta-analysis",
  "systematic review with meta-analysis": "systematic review or meta-analysis",
  "umbrella review": "systematic review or meta-analysis",
  "randomized controlled trial": "randomized trial",
  "scoping review": "other review",
  "narrative review": "other review",
  "study protocol": "study protocol",
};

export function levelOfDesign(design: string | null | undefined): EvidenceLevel {
  if (!design) return "not stated";
  return DESIGN_LEVEL[design] ?? "other study";
}

export function levelOfPaper(evidence: Evidence | undefined): EvidenceLevel {
  return levelOfDesign(evidence?.study_design.status === "unavailable" ? null : evidence?.study_design.value);
}

/** What kind of statement this is, in plain words. AI interpretation is always named as such. */
export function claimKindLabel(claim: Claim): string {
  if (claim.kind === "synthesis") return `Combined finding · ${new Set(claim.sources.map((s) => s.paper_id)).size} papers`;
  if (claim.kind === "inference") return "AI interpretation";
  return "Reported finding";
}

export function capitalise(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** A field's value, or the honest absence: "not found in the abstract" is never "not studied". */
export function fieldText(evidence: Evidence | undefined, field: "population" | "intervention" | "comparator" | "outcomes" | "sample_size"): string | null {
  if (!evidence) return null;
  const value = evidence[field];
  if (value.status === "unavailable") return null;
  if (field === "outcomes") return capitalise(evidence.outcomes.values.join("; "));
  if (field === "sample_size") {
    const parts = [evidence.sample_size.participants && `${evidence.sample_size.participants} participants`, evidence.sample_size.studies && `${evidence.sample_size.studies} studies`];
    return parts.filter(Boolean).join(" · ") || null;
  }
  const text = (value as { value: string | null }).value;
  return text ? capitalise(text) : null;
}
