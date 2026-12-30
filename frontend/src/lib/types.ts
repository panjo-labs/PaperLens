// Shapes returned by the PaperLens backend (see backend/app/schemas). Only the fields the frontend reads are typed.

export type FieldStatus = "stated" | "inferred" | "unavailable";

export interface SourceSpan {
  origin: "abstract" | "title";
  text: string;
  section: string | null;
  start: number | null;
  end: number | null;
}

export interface Paper {
  id: string;
  title: string;
  authors: string[];
  abstract: string | null;
  journal: string | null;
  publication_date: string | null;
  doi: string | null;
  volume?: string | null;
  issue?: string | null;
  pages?: string | null;
  source: string;
  source_id: string;
  url: string | null;
  source_ids: string[];
  provider_ranks: Record<string, number>;
  rank_score: number | null;
}

interface Field {
  status: FieldStatus;
  sources: SourceSpan[];
}

export interface Evidence {
  paper_id: string;
  abstract_status: "present" | "empty" | "missing";
  study_design: Field & { value: string | null };
  population: Field & { value: string | null };
  sample_size: Field & { participants: number | null; studies: number | null };
  intervention: Field & { value: string | null };
  comparator: Field & { value: string | null };
  outcomes: Field & { values: string[] };
  limitations: Field & { values: string[] };
  findings: Field & { items: { kind: string; source: SourceSpan; statistics: string[] }[] };
}

export type EvidenceLevel =
  | "systematic review or meta-analysis"
  | "randomized trial"
  | "other review"
  | "other study"
  | "study protocol"
  | "not stated";

export interface Claim {
  text: string;
  kind: "direct" | "synthesis" | "inference";
  evidence_level: EvidenceLevel;
  topic: string | null;
  sources: { paper_id: string; quote: SourceSpan; study_design: string | null }[];
}

export interface Synthesis {
  status: "answered" | "insufficient_evidence" | "unavailable";
  claims: Claim[];
  papers_considered: string[];
  rejected_claims: number;
  reasons: string[];
  verification: "code" | "code+model";
}

export interface ProviderStatus {
  status: "ok" | "error";
  paper_count: number;
  error: string | null;
}

export interface ResearchResponse {
  question: string;
  queries_used: string[];
  papers: Paper[];
  provider_status: Record<string, ProviderStatus>;
  evidence: Record<string, Evidence>;
  synthesis: Synthesis | null;
}

export interface User {
  id: number;
  email: string;
}

export interface Project {
  id: number;
  name: string;
  description: string;
  archived: boolean;
  paper_counts: { to_read: number; reading: number; done: number };
  open_tasks: number;
  updated_at: string;
}

export type PaperStatus = "to_read" | "reading" | "done";

export interface SavedPaper {
  id: number;
  project_id: number;
  paper: Paper;
  status: PaperStatus;
  notes: string;
  tags: string[];
  updated_at: string;
}

export interface Task {
  id: number;
  title: string;
  done: boolean;
  project_id: number | null;
  due_date: string | null; // YYYY-MM-DD
}

export interface Activity {
  kind: string;
  summary: string;
  project_id: number | null;
  created_at: string;
}

export interface Dashboard {
  projects: Project[];
  continue_reading: SavedPaper[];
  open_tasks: Task[];
  recent_activity: Activity[];
}

// --- project workspace -------------------------------------------------------------------------------------------

export interface Citation {
  entry_id: number;
  paper_id: string;
  style: "apa" | "vancouver";
  text: string;
  html: string; // the same with the journal in italics; built and escaped by the backend
}

/** One value of a table: found in the abstract (with the sentence it came from) or not found. */
export interface Cell {
  value: string | null;
  status: FieldStatus;
  quote: SourceSpan | null;
  quotes: SourceSpan[];
}

export interface EvidenceMap {
  project_id: number;
  dimensions: string[];
  rows: { entry_id: number; paper_id: string; title: string; year: string | null; has_abstract: boolean; cells: Record<string, Cell> }[];
  coverage: { dimension: string; values: { value: string; entry_ids: number[] }[]; not_found: number[] }[];
  stated_gaps: { entry_id: number; kind: "limitation" | "future research" | "uncertainty"; text: string }[];
  notes: string[];
}

export interface Comparison {
  papers: string[];
  evidence: Record<string, Evidence>;
  table: { dimension: string; group: "parameters" | "results" | "limitations"; cells: Record<string, Cell>; differs: boolean | null }[];
  stated_gaps: { paper_id: string; kind: "limitation" | "future research" | "uncertainty"; quote: SourceSpan }[];
  analysis: Synthesis | null;
}

export type NodeType = "paper" | "researcher" | "journal" | "institution";
export type PaperRole = "saved" | "reference" | "citing" | "related";

export interface NetworkNode {
  id: string;
  type: NodeType;
  label: string;
  role: PaperRole | null;
  year: number | null;
  cited_by_count: number | null;
  country: string | null;
  url: string | null;
}

export interface NetworkEdge {
  source: string;
  target: string;
  type: "author_of" | "cites" | "co_authored_with" | "published_in" | "affiliated_with" | "related_to";
  weight: number;
}

export interface NetworkPaper {
  id: string;
  title: string;
  year: number | null;
  doi: string | null;
  journal: string | null;
  authors: { id: string; name: string }[];
  cited_by_count: number;
  role: PaperRole;
  entry_id: number | null;
  cites_in_network: string[];
  cited_by_in_network: string[];
}

export interface NetworkResearcher {
  id: string;
  name: string;
  orcid: string | null;
  institutions: string[];
  papers_in_network: string[];
  coauthors_in_network: string[];
}

export interface ProjectNetwork {
  project_id: number;
  status: "built" | "empty" | "unavailable";
  reasons: string[];
  built_at: string | null;
  source: string;
  nodes: NetworkNode[];
  edges: NetworkEdge[];
  papers: NetworkPaper[];
  researchers: NetworkResearcher[];
  unresolved: { entry_id: number; title: string; reason: string }[];
}

export interface ResearcherProfile {
  id: string;
  name: string;
  orcid: string | null;
  works_count: number;
  cited_by_count: number;
  h_index: number | null;
  institutions: { name: string; country: string | null }[];
  top_works: NetworkPaper[];
  coauthors_in_project: { id: string; name: string }[];
  papers_in_project: string[];
}
