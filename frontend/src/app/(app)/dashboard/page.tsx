"use client";

import { CircleAlert, Plus, RotateCcw, Search } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { useAuth } from "@/components/auth-provider";
import { ReadingBar, ReadingLegend } from "@/components/dashboard/reading-bar";
import { announceProjectsChanged } from "@/components/shell/use-projects";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, api } from "@/lib/api";
import type { Dashboard, Task } from "@/lib/types";
import { cn } from "@/lib/utils";

/** "3 min ago", "yesterday", "12 Mar": short, plain relative times. */
function ago(iso: string): string {
  const then = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`);
  const minutes = Math.round((Date.now() - then.getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days === 1) return "yesterday";
  if (days < 7) return `${days} days ago`;
  return then.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

const today = () => new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD in local time

function dueText(due: string): string {
  return new Date(`${due}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

function Section({ title, aside, children }: { title: string; aside?: React.ReactNode; children: React.ReactNode }) {
  const id = `section-${title.toLowerCase().replace(/\s+/g, "-")}`;
  return (
    <section aria-labelledby={id} className="rounded-lg border bg-card">
      <div className="flex min-h-10 flex-wrap items-center justify-between gap-2 border-b px-4 py-2">
        <h2 id={id} className="text-[13px] font-semibold">{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="px-4 py-5 text-[13px] text-muted-foreground">{children}</p>;
}

function AddTask({ projects, onAdded }: { projects: Dashboard["projects"]; onAdded: (task: Task) => void }) {
  const [title, setTitle] = useState("");
  const [projectId, setProjectId] = useState("");
  const [due, setDue] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim()) return;
    setBusy(true);
    try {
      onAdded(await api.addTask(title.trim(), projectId ? Number(projectId) : null, due || null));
      setTitle("");
      setDue("");
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "The task could not be added.");
    } finally {
      setBusy(false);
    }
  }

  const field = "h-8 rounded-md border border-input bg-background px-2 text-[13px] outline-none focus-visible:border-ring";
  return (
    <form onSubmit={submit} className="flex flex-wrap gap-2 border-b px-4 py-3">
      <label htmlFor="task-title" className="sr-only">New task</label>
      <input id="task-title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Add a task, e.g. Screen abstracts for the review" maxLength={500} className={cn(field, "min-w-0 flex-1 basis-56 placeholder:text-faint")} />
      <label htmlFor="task-project" className="sr-only">Project</label>
      <select id="task-project" value={projectId} onChange={(e) => setProjectId(e.target.value)} className={cn(field, "max-w-44")}>
        <option value="">No project</option>
        {projects.map((p) => (
          <option key={p.id} value={p.id}>{p.name}</option>
        ))}
      </select>
      <label htmlFor="task-due" className="sr-only">Due date (optional)</label>
      <input id="task-due" type="date" value={due} onChange={(e) => setDue(e.target.value)} className={cn(field, "tabular")} />
      <Button type="submit" size="sm" variant="outline" disabled={busy || !title.trim()}>
        <Plus aria-hidden /> Add
      </Button>
    </form>
  );
}

export default function DashboardPage() {
  const { user, ready } = useAuth();
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .dashboard()
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : "The dashboard could not be loaded."));
  }, []);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  async function toggle(task: Task) {
    // Update the list right away, then undo if the server refuses.
    setData((d) => d && { ...d, open_tasks: d.open_tasks.filter((t) => t.id !== task.id) });
    try {
      await api.setTaskDone(task.id, true);
      announceProjectsChanged();
      toast.success("Task done", { action: { label: "Undo", onClick: () => void api.setTaskDone(task.id, false).then(load) } });
      load();
    } catch {
      toast.error("The task could not be updated.");
      load();
    }
  }

  const header = (
    <header className="flex h-11 shrink-0 items-center justify-between border-b bg-card px-4">
      <h1 className="text-[13px] font-medium">Dashboard</h1>
      <Button asChild size="sm" variant="outline">
        <Link href="/?focus=1"><Search aria-hidden /> New search</Link>
      </Button>
    </header>
  );

  if (ready && !user) {
    return (
      <div className="flex h-full flex-col">
        {header}
        <div className="flex flex-1 items-center justify-center p-6">
          <div className="max-w-sm text-center">
            <h2 className="text-[16px] font-semibold">Your projects live here</h2>
            <p className="mt-2 text-[13.5px] leading-[1.55] text-muted-foreground">Sign in to see your projects, the papers you are reading, open tasks and recent activity.</p>
            <div className="mt-4 flex justify-center gap-2">
              <Button asChild size="sm"><Link href="/sign-in?next=/dashboard">Sign in</Link></Button>
              <Button asChild size="sm" variant="outline"><Link href="/sign-up?next=/dashboard">Create an account</Link></Button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const projects = data?.projects ?? [];
  const saved = projects.reduce((n, p) => n + p.paper_counts.to_read + p.paper_counts.reading + p.paper_counts.done, 0);
  const stats = [
    { label: "Active projects", value: projects.length },
    { label: "Papers saved", value: saved },
    { label: "Reading now", value: projects.reduce((n, p) => n + p.paper_counts.reading, 0) },
    { label: "Open tasks", value: data?.open_tasks.length ?? 0 },
  ];
  const projectName = (id: number | null) => projects.find((p) => p.id === id)?.name;

  return (
    <div className="flex h-full flex-col">
      {header}
      <div className="@container min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-[1180px] flex-col gap-4 p-4 pb-10">
          {error && (
            <div role="alert" className="flex flex-wrap items-center gap-3 rounded-lg border border-destructive/40 px-4 py-3 text-[13px]">
              <CircleAlert className="size-4 text-destructive" aria-hidden />
              <span className="flex-1">{error}</span>
              <Button size="sm" variant="outline" onClick={load}><RotateCcw aria-hidden /> Try again</Button>
            </div>
          )}

          {!data && !error && (
            <div className="flex flex-col gap-4" role="status" aria-label="Loading the dashboard">
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-48 w-full" />
            </div>
          )}

          {data && (
            <>
              <dl className="grid grid-cols-2 overflow-hidden rounded-lg border bg-card @2xl:grid-cols-4">
                {stats.map((s, i) => (
                  <div key={s.label} className={cn("px-4 py-3", i % 2 === 1 && "border-l", i >= 2 && "border-t @2xl:border-t-0", i === 2 && "@2xl:border-l")}>
                    <dt className="text-[12px] text-muted-foreground">{s.label}</dt>
                    <dd className="tabular mt-0.5 text-[22px] font-semibold leading-tight">{s.value}</dd>
                  </div>
                ))}
              </dl>

              <div className="grid gap-4 @4xl:grid-cols-[minmax(0,1fr)_380px]">
                <div className="flex min-w-0 flex-col gap-4">
                  <Section title="Projects" aside={projects.length > 0 && <ReadingLegend />}>
                    {projects.length === 0 ? (
                      <Empty>
                        No projects yet. <Link href="/" className="text-primary underline underline-offset-2">Run a search</Link> and use “Save to project” on any paper to start one.
                      </Empty>
                    ) : (
                      <ul>
                        {projects.map((p) => {
                          const c = p.paper_counts;
                          const total = c.to_read + c.reading + c.done;
                          return (
                            <li key={p.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1.5 border-b px-4 py-2.5 last:border-b-0 @2xl:grid-cols-[minmax(0,1fr)_160px_88px_56px_72px]">
                              <Link href={`/projects/${p.id}`} className="truncate text-[13.5px] font-medium hover:text-primary">{p.name}</Link>
                              <span className="tabular text-right text-[12px] text-faint @2xl:order-last">{ago(p.updated_at)}</span>
                              <div className="col-span-2 @2xl:col-span-1">
                                <ReadingBar counts={c} />
                                <span className="sr-only">{c.to_read} to read, {c.reading} reading, {c.done} done.</span>
                              </div>
                              <span className="tabular text-[12px] text-muted-foreground">
                                {total === 0 ? "No papers" : `${c.done} of ${total} done`}
                              </span>
                              <span className="tabular text-right text-[12px] text-muted-foreground @2xl:text-left">
                                {p.open_tasks} {p.open_tasks === 1 ? "task" : "tasks"}
                              </span>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </Section>

                  <Section title="Continue reading">
                    {data.continue_reading.length === 0 ? (
                      <Empty>Papers you mark as “Reading” in a project appear here.</Empty>
                    ) : (
                      <ul>
                        {data.continue_reading.map((entry) => (
                          <li key={entry.id} className="border-b last:border-b-0">
                            <Link href={`/projects/${entry.project_id}`} className="block px-4 py-2.5 hover:bg-accent">
                              <span className="line-clamp-1 text-[13.5px]">{entry.paper.title}</span>
                              <span className="mt-0.5 block text-[12px] text-faint">
                                {projectName(entry.project_id) ?? "Project"} · {entry.paper.journal ?? entry.paper.source} {entry.paper.publication_date ? `· ${entry.paper.publication_date.slice(0, 4)}` : ""}
                              </span>
                            </Link>
                          </li>
                        ))}
                      </ul>
                    )}
                  </Section>
                </div>

                <div className="flex min-w-0 flex-col gap-4">
                  <Section title="Open tasks">
                    <AddTask projects={projects} onAdded={() => { announceProjectsChanged(); load(); }} />
                    {data.open_tasks.length === 0 ? (
                      <Empty>No open tasks.</Empty>
                    ) : (
                      <ul>
                        {data.open_tasks.map((task) => {
                          const overdue = task.due_date !== null && task.due_date < today();
                          return (
                            <li key={task.id} className="flex items-start gap-3 border-b px-4 py-2.5 last:border-b-0">
                              <input
                                id={`task-${task.id}`}
                                type="checkbox"
                                onChange={() => void toggle(task)}
                                className="mt-0.5 size-4 shrink-0 accent-primary"
                              />
                              <label htmlFor={`task-${task.id}`} className="min-w-0 flex-1 cursor-pointer">
                                <span className="block text-[13.5px] leading-[1.45]">{task.title}</span>
                                <span className="mt-0.5 flex flex-wrap gap-x-2 text-[12px] text-faint">
                                  {projectName(task.project_id) && <span>{projectName(task.project_id)}</span>}
                                  {task.due_date && (
                                    <span className={cn("tabular", overdue && "font-medium text-warning")}>
                                      {overdue ? `Overdue · was due ${dueText(task.due_date)}` : `Due ${dueText(task.due_date)}`}
                                    </span>
                                  )}
                                </span>
                              </label>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </Section>

                  <Section title="Recent activity">
                    {data.recent_activity.length === 0 ? (
                      <Empty>Nothing yet. Saving papers, editing notes and finishing tasks show up here.</Empty>
                    ) : (
                      <ol className="py-1">
                        {data.recent_activity.map((a, i) => (
                          <li key={i} className="flex gap-3 px-4 py-1.5 text-[13px]">
                            <span className="min-w-0 flex-1 text-muted-foreground">{a.summary}</span>
                            <time dateTime={a.created_at} className="tabular shrink-0 text-[12px] text-faint">{ago(a.created_at)}</time>
                          </li>
                        ))}
                      </ol>
                    )}
                  </Section>
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
