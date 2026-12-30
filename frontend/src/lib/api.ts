// Talks to the PaperLens backend. The session token lives in localStorage and is sent as a bearer token.

import type {
  Citation,
  Comparison,
  Dashboard,
  EvidenceMap,
  Paper,
  PaperStatus,
  Project,
  ProjectNetwork,
  ResearcherProfile,
  ResearchResponse,
  SavedPaper,
  Task,
  User,
} from "./types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
const TOKEN_KEY = "paperlens.token";

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null; // private mode or storage blocked: behave as signed out
  }
}

export function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: the session lasts until the tab closes */
  }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

/** The backend sends either {"detail": "message"} or FastAPI's list of field errors; turn both into one sentence. */
function messageFrom(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown })?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) {
    const first = detail[0] as { msg?: string; loc?: unknown[] };
    const field = Array.isArray(first.loc) ? String(first.loc[first.loc.length - 1]) : "";
    return field && first.msg ? `${field}: ${first.msg}` : first.msg ?? "The request was not valid.";
  }
  if (status === 0) return "The PaperLens server could not be reached. Check that it is running.";
  return `The server answered with an error (${status}).`;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, messageFrom(null, 0));
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, messageFrom(body, response.status));
  return body as T;
}

export const api = {
  register: (email: string, password: string) =>
    request<{ user: User; token: string }>("/auth/register", { method: "POST", body: JSON.stringify({ email, password }) }),
  login: (email: string, password: string) =>
    request<{ user: User; token: string }>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  me: () => request<User>("/auth/me"),
  projects: () => request<Project[]>("/projects"),
  createProject: (name: string) => request<Project>("/projects", { method: "POST", body: JSON.stringify({ name }) }),
  savePaper: (projectId: number, paper: Paper) =>
    request<unknown>(`/projects/${projectId}/papers`, { method: "POST", body: JSON.stringify({ paper }) }),
  dashboard: () => request<Dashboard>("/dashboard"),
  addTask: (title: string, projectId: number | null, dueDate: string | null) =>
    request<Task>("/tasks", { method: "POST", body: JSON.stringify({ title, project_id: projectId, due_date: dueDate }) }),
  setTaskDone: (taskId: number, done: boolean) =>
    request<Task>(`/tasks/${taskId}`, { method: "PATCH", body: JSON.stringify({ done }) }),
  deleteTask: (taskId: number) => request<void>(`/tasks/${taskId}`, { method: "DELETE" }),
  projectTasks: (projectId: number) => request<Task[]>(`/tasks?project_id=${projectId}`),

  // project workspace
  project: (id: number) => request<Project>(`/projects/${id}`),
  renameProject: (id: number, name: string) => request<Project>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify({ name }) }),
  projectPapers: (id: number) => request<SavedPaper[]>(`/projects/${id}/papers`),
  updatePaper: (projectId: number, entryId: number, change: { status?: PaperStatus; notes?: string; tags?: string[] }) =>
    request<SavedPaper>(`/projects/${projectId}/papers/${entryId}`, { method: "PATCH", body: JSON.stringify(change) }),
  removePaper: (projectId: number, entryId: number) => request<void>(`/projects/${projectId}/papers/${entryId}`, { method: "DELETE" }),
  citations: (projectId: number, style: "apa" | "vancouver") => request<Citation[]>(`/projects/${projectId}/citations?style=${style}`),
  evidenceMap: (projectId: number) => request<EvidenceMap>(`/projects/${projectId}/evidence-map`),
  compare: (papers: Paper[]) => request<Comparison>("/compare", { method: "POST", body: JSON.stringify({ papers }) }),
  network: (projectId: number, refresh = false) => request<ProjectNetwork>(`/projects/${projectId}/network${refresh ? "?refresh=true" : ""}`),
  researcher: (projectId: number, authorId: string) =>
    request<ResearcherProfile>(`/projects/${projectId}/network/researchers/${encodeURIComponent(authorId)}`),
};

/** Download the project's references as a BibTeX or RIS file (needs the sign-in token, so it goes through fetch). */
export async function downloadCitations(projectId: number, format: "bibtex" | "ris"): Promise<void> {
  const token = getToken();
  const response = await fetch(`${API_URL}/projects/${projectId}/citations/export?format=${format}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  }).catch(() => null);
  if (!response?.ok) throw new ApiError(response?.status ?? 0, "The file could not be exported. Please try again.");
  const url = URL.createObjectURL(await response.blob());
  const link = Object.assign(document.createElement("a"), { href: url, download: `paperlens-project-${projectId}.${format === "bibtex" ? "bib" : "ris"}` });
  link.click();
  URL.revokeObjectURL(url);
}

export type StreamStage = "papers" | "evidence" | "synthesis_started" | "synthesis" | "done" | "error";
export type StreamEvent = { stage: StreamStage; data: Partial<ResearchResponse> & { all_providers_failed?: boolean; detail?: string } };

/**
 * POST /research/stream and yield each Server-Sent Event as it arrives. (EventSource cannot POST, so this reads the
 * response body directly.) A question with no searchable terms comes back as a plain 422 before any event.
 */
export async function* streamResearch(question: string, signal: AbortSignal): AsyncGenerator<StreamEvent> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}/research/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({ question }),
      signal,
    });
  } catch (error) {
    if ((error as Error).name === "AbortError") return;
    throw new ApiError(0, messageFrom(null, 0));
  }
  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, messageFrom(body, response.status));
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let split: number;
    while ((split = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, split);
      buffer = buffer.slice(split + 2);
      let stage = "";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) stage = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (stage) yield { stage: stage as StreamStage, data: data ? JSON.parse(data) : {} };
    }
  }
}
