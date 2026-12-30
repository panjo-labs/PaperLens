"use client";

import { CircleAlert, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { CitationsTab } from "@/components/project/citations-tab";
import { CompareTab } from "@/components/project/compare-tab";
import { EvidenceMapTab } from "@/components/project/evidence-map-tab";
import { NetworkTab } from "@/components/project/network-tab";
import { PapersTab } from "@/components/project/papers-tab";
import { TasksTab } from "@/components/project/tasks-tab";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, api } from "@/lib/api";
import type { Project, SavedPaper } from "@/lib/types";
import { cn } from "@/lib/utils";

const TABS = [
  { key: "papers", label: "Papers" },
  { key: "compare", label: "Compare" },
  { key: "evidence", label: "Evidence map" },
  { key: "citations", label: "Citations" },
  { key: "network", label: "Network" },
  { key: "tasks", label: "Tasks" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

function ProjectScreen() {
  const { id } = useParams<{ id: string }>();
  const projectId = Number(id);
  const params = useSearchParams();
  const router = useRouter();
  const { user, ready } = useAuth();
  const tab: TabKey = TABS.some((t) => t.key === params.get("tab")) ? (params.get("tab") as TabKey) : "papers";

  const [project, setProject] = useState<Project | null>(null);
  const [papers, setPapers] = useState<SavedPaper[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  // The project and its papers are shared by every tab; tabs reload them after a change.
  const reload = useCallback(() => {
    Promise.all([api.project(projectId), api.projectPapers(projectId)])
      .then(([p, list]) => {
        setProject(p);
        // Oldest first, by entry id, so a paper keeps its P number when it is edited.
        setPapers([...list].sort((a, b) => a.id - b.id));
        setError(null);
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : "This project could not be loaded."));
  }, [projectId]);

  useEffect(() => {
    if (user) reload();
  }, [user, reload]);

  const go = useCallback(
    (key: TabKey, extra = "") => router.push(`/projects/${projectId}?tab=${key}${extra}`, { scroll: false }),
    [router, projectId],
  );

  // Keys 1-6 switch tabs (ignored while typing).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable || event.ctrlKey || event.metaKey || event.altKey) return;
      const index = Number(event.key) - 1;
      if (index >= 0 && index < TABS.length) go(TABS[index].key);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go]);

  if (ready && !user) {
    return (
      <div className="flex h-full items-center justify-center p-6 text-center">
        <div>
          <h1 className="text-[16px] font-semibold">Sign in to open this project</h1>
          <Button asChild size="sm" className="mt-4"><Link href={`/sign-in?next=/projects/${projectId}`}>Sign in</Link></Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <header className="shrink-0 border-b bg-card">
        <div className="flex h-11 items-center gap-2 px-4">
          {project ? (
            <h1 className="truncate text-[13px] font-medium">{project.name}</h1>
          ) : (
            <Skeleton className="h-4 w-48" />
          )}
          {papers && <span className="tabular text-[12px] text-faint">· {papers.length} {papers.length === 1 ? "paper" : "papers"}</span>}
        </div>
        <nav aria-label="Project sections" className="-mb-px flex gap-1 overflow-x-auto px-2">
          {TABS.map((t, i) => (
            <Link
              key={t.key}
              href={`/projects/${projectId}?tab=${t.key}`}
              scroll={false}
              aria-current={tab === t.key ? "page" : undefined}
              title={`${t.label} (${i + 1})`}
              className={cn(
                "shrink-0 border-b-2 border-transparent px-2.5 pb-2 pt-1 text-[13px] text-muted-foreground hover:text-foreground",
                tab === t.key && "border-foreground font-medium text-foreground",
              )}
            >
              {t.label}
            </Link>
          ))}
        </nav>
      </header>

      <div className="min-h-0 flex-1">
        {error ? (
          <div role="alert" className="m-4 flex flex-wrap items-center gap-3 rounded-lg border border-destructive/40 px-4 py-3 text-[13px]">
            <CircleAlert className="size-4 text-destructive" aria-hidden />
            <span className="flex-1">{error}</span>
            <Button size="sm" variant="outline" onClick={reload}><RotateCcw aria-hidden /> Try again</Button>
          </div>
        ) : !papers || !project ? (
          <div className="flex flex-col gap-2 p-4" role="status" aria-label="Loading the project">
            {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-10 w-full" />)}
          </div>
        ) : (
          <>
            {tab === "papers" && <PapersTab projectId={projectId} papers={papers} onChange={reload} onCompare={(ids) => go("compare", `&ids=${ids.join(",")}`)} />}
            {tab === "compare" && <CompareTab papers={papers} initialIds={params.get("ids")} />}
            {tab === "evidence" && <EvidenceMapTab projectId={projectId} papers={papers} />}
            {tab === "citations" && <CitationsTab projectId={projectId} papers={papers} />}
            {tab === "network" && <NetworkTab projectId={projectId} papers={papers} />}
            {tab === "tasks" && <TasksTab projectId={projectId} onChange={reload} />}
          </>
        )}
      </div>
    </div>
  );
}

export default function ProjectPage() {
  return (
    <Suspense>
      <ProjectScreen />
    </Suspense>
  );
}
