"use client";

import { ExternalLink, RefreshCw, Search } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { NetworkGraph, ROLE_TEXT, TYPE_TEXT, type Layout } from "@/components/project/network-graph";
import { NoPapers, TabError, paperNumber } from "@/components/project/shared";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useWide } from "@/hooks/use-wide";
import { ApiError, api } from "@/lib/api";
import type { NodeType, ProjectNetwork, ResearcherProfile, SavedPaper } from "@/lib/types";
import { cn } from "@/lib/utils";

type View = "papers" | "graph" | "researchers";
const ALL_TYPES: NodeType[] = ["paper", "researcher", "journal", "institution"];
const ROLE_ORDER = { saved: 0, reference: 1, citing: 2, related: 3 } as const;

function Segmented<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: { key: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className="flex rounded-md border border-input p-0.5">
      {options.map((o) => (
        <button key={o.key} type="button" role="radio" aria-checked={value === o.key} onClick={() => onChange(o.key)}
          className={cn("h-6 rounded-[5px] px-2.5 text-[12px] text-muted-foreground hover:text-foreground", value === o.key && "bg-accent font-medium text-foreground")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Legend: shape says what a node is, colour says how a paper relates to your project. */
function Legend({ layout }: { layout: Layout }) {
  const swatch = "inline-block size-2.5 rounded-full";
  return (
    <ul className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted-foreground" aria-label="Legend">
      <li className="flex items-center gap-1.5"><span className={cn(swatch, "bg-foreground ring-1 ring-foreground/50 ring-offset-1 ring-offset-card")} />In your project</li>
      <li className="flex items-center gap-1.5"><span className={cn(swatch, "bg-graph-reference")} />Cited by your papers</li>
      <li className="flex items-center gap-1.5"><span className={cn(swatch, "bg-graph-citing")} />Cites your papers</li>
      <li className="flex items-center gap-1.5"><span className={cn(swatch, "bg-graph-other")} />Related</li>
      {layout === "network" && (
        <li className="flex items-center gap-1.5 text-faint">■ researcher · ◆ journal · ▲ institution</li>
      )}
      <li className="text-faint">Bigger circle = cited more</li>
    </ul>
  );
}

export function NetworkTab({ projectId, papers }: { projectId: number; papers: SavedPaper[] }) {
  const wide = useWide();
  const [network, setNetwork] = useState<ProjectNetwork | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [view, setView] = useState<View>("graph");
  const [layout, setLayout] = useState<Layout>("timeline");
  const [types, setTypes] = useState<Set<NodeType>>(() => new Set(ALL_TYPES));
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);

  // Loads the network; `refresh` asks the server to rebuild it from OpenAlex. State is only set after the answer.
  const load = useCallback(
    (refresh = false) =>
      api
        .network(projectId, refresh)
        .then((n) => (setNetwork(n), setError(null)))
        .catch((err) => setError(err instanceof ApiError ? err.message : "The network could not be loaded."))
        .finally(() => setLoading(false)),
    [projectId],
  );
  useEffect(() => void load(), [load]);
  const rebuild = () => {
    setLoading(true);
    void load(true);
  };

  const select = useCallback(
    (id: string) => {
      setSelectedId(id);
      if (!wide) setSheetOpen(true);
    },
    [wide],
  );

  const sortedPapers = useMemo(
    () => [...(network?.papers ?? [])].sort((a, b) => ROLE_ORDER[a.role] - ROLE_ORDER[b.role] || (b.year ?? 0) - (a.year ?? 0)),
    [network],
  );
  const sortedResearchers = useMemo(
    () => [...(network?.researchers ?? [])].sort((a, b) => b.papers_in_network.length - a.papers_in_network.length || a.name.localeCompare(b.name)),
    [network],
  );

  if (papers.length === 0) return <NoPapers />;
  if (error) return <TabError message={error} onRetry={() => void load()} />;
  if (!network || (loading && !network)) {
    return (
      <div className="flex flex-col gap-3 p-4" role="status">
        <p className="text-[12.5px] text-faint">Looking up your papers in OpenAlex and building their network… the first time can take up to a minute.</p>
        <Skeleton className="h-[420px] w-full" />
      </div>
    );
  }
  if (network.status !== "built") {
    return (
      <div className="m-4 rounded-lg border border-warning/40 bg-warning-wash p-4" role="status">
        <h2 className="text-[14px] font-semibold text-warning">{network.status === "empty" ? "No network to show yet" : "The network is unavailable right now"}</h2>
        <ul className="mt-2 flex list-disc flex-col gap-1 pl-5 text-[13px]">{network.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        <Button size="sm" variant="outline" className="mt-3" onClick={rebuild}><RefreshCw aria-hidden /> Try again</Button>
      </div>
    );
  }

  const q = query.trim().toLowerCase();
  const matchingPapers = sortedPapers.filter((p) => !q || p.title.toLowerCase().includes(q));
  const matchingResearchers = sortedResearchers.filter((r) => !q || r.name.toLowerCase().includes(q));
  const panel = selectedId && <DetailPanel key={selectedId} network={network} projectId={projectId} papers={papers} id={selectedId} onSelect={select} />;

  return (
    <div className="flex h-full">
      <section className="flex min-w-0 flex-1 flex-col bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b px-4 py-2">
          <Segmented label="Network view" value={view} onChange={setView} options={[{ key: "papers", label: "Papers" }, { key: "graph", label: "Graph" }, { key: "researchers", label: "Researchers" }]} />
          {view === "graph" && <Segmented label="Graph layout" value={layout} onChange={setLayout} options={[{ key: "timeline", label: "Timeline" }, { key: "network", label: "Network" }]} />}
          <div className="relative min-w-40 flex-1">
            <Search className="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-faint" aria-hidden />
            <label htmlFor="network-search" className="sr-only">Search the network</label>
            <input
              id="network-search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key !== "Enter" || !q) return;
                const hit = network.nodes.find((n) => n.label.toLowerCase().includes(q));
                if (hit) select(hit.id);
              }}
              placeholder={view === "researchers" ? "Find a researcher…" : "Find a paper, researcher or journal… (Enter selects)"}
              className="h-7 w-full rounded-md border border-input bg-background pl-7 pr-2 text-[12.5px] outline-none placeholder:text-faint focus-visible:border-ring"
            />
          </div>
          <Button size="sm" variant="ghost" disabled={loading} onClick={rebuild} title="Rebuild from OpenAlex">
            <RefreshCw className={cn(loading && "animate-spin")} aria-hidden /> Refresh
          </Button>
        </div>

        {view === "graph" && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-1.5">
            <Legend layout={layout} />
            {layout === "network" && (
              <fieldset className="flex flex-wrap gap-3 text-[12px]">
                <legend className="sr-only">Show node types</legend>
                {ALL_TYPES.map((t) => (
                  <label key={t} className="flex items-center gap-1.5 text-muted-foreground">
                    <input type="checkbox" className="size-3.5 accent-primary" checked={types.has(t)} disabled={t === "paper"}
                      onChange={() => setTypes((s) => { const n = new Set(s); if (n.has(t)) n.delete(t); else n.add(t); return n; })} />
                    {TYPE_TEXT[t]}s
                  </label>
                ))}
              </fieldset>
            )}
          </div>
        )}

        <div className="min-h-0 flex-1 overflow-y-auto">
          {view === "graph" && <NetworkGraph network={network} layout={layout} types={types} query={query} selectedId={selectedId} onSelect={select} />}

          {view === "papers" && (
            <ol aria-label="Papers in the network">
              {matchingPapers.map((p) => (
                <li key={p.id}>
                  <button type="button" onClick={() => select(p.id)} aria-current={p.id === selectedId ? "true" : undefined}
                    className={cn("grid w-full grid-cols-[12px_minmax(0,1fr)_auto] items-center gap-x-3 border-b px-4 py-2.5 text-left hover:bg-accent md:grid-cols-[12px_minmax(0,1fr)_150px_44px_80px]", p.id === selectedId && "bg-accent")}>
                    <span className={cn("size-2.5 rounded-full", p.role === "saved" ? "bg-foreground" : p.role === "reference" ? "bg-graph-reference" : p.role === "citing" ? "bg-graph-citing" : "bg-graph-other")} aria-hidden />
                    <span className="line-clamp-2 text-[13.5px] md:line-clamp-1">{p.title}</span>
                    <span className="hidden text-[12px] text-muted-foreground md:block">{ROLE_TEXT[p.role]}</span>
                    <span className="tabular hidden text-[12px] text-muted-foreground md:block">{p.year ?? "—"}</span>
                    <span className="tabular text-right text-[12px] text-muted-foreground">cited {p.cited_by_count}×</span>
                  </button>
                </li>
              ))}
              {matchingPapers.length === 0 && <li className="px-4 py-5 text-[13px] text-muted-foreground">No papers match “{query}”.</li>}
            </ol>
          )}

          {view === "researchers" && (
            <ol aria-label="Researchers in the network">
              {matchingResearchers.map((r) => (
                <li key={r.id}>
                  <button type="button" onClick={() => select(r.id)} aria-current={r.id === selectedId ? "true" : undefined}
                    className={cn("flex w-full items-center gap-3 border-b px-4 py-2.5 text-left hover:bg-accent", r.id === selectedId && "bg-accent")}>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13.5px] font-medium">{r.name}</span>
                      <span className="block truncate text-[12px] text-faint">{r.institutions.join(" · ") || "Institution not listed in OpenAlex"}</span>
                    </span>
                    <span className="tabular shrink-0 text-right text-[12px] text-muted-foreground">
                      {r.papers_in_network.length} {r.papers_in_network.length === 1 ? "paper" : "papers"}<br />
                      {r.coauthors_in_network.length} co-authors
                    </span>
                  </button>
                </li>
              ))}
              {matchingResearchers.length === 0 && <li className="px-4 py-5 text-[13px] text-muted-foreground">No researchers match “{query}”.</li>}
            </ol>
          )}
        </div>

        <p className="border-t px-4 py-1.5 text-[11.5px] text-faint">
          Data: {network.source}{network.built_at && ` · built ${new Date(network.built_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}`}
          {network.unresolved.length > 0 && ` · ${network.unresolved.length} saved ${network.unresolved.length === 1 ? "paper" : "papers"} not found in OpenAlex`}
        </p>
      </section>

      {wide ? (
        <aside aria-label="Selected item" className="w-[360px] shrink-0 overflow-y-auto border-l bg-card">
          {panel || <p className="p-5 text-[13px] text-faint">Select a paper or researcher to see how it connects to your project.</p>}
        </aside>
      ) : (
        <Sheet open={sheetOpen && selectedId !== null} onOpenChange={setSheetOpen}>
          <SheetContent side="right" className="w-full overflow-y-auto bg-card p-0 sm:max-w-md">
            <SheetTitle className="sr-only">Selected item</SheetTitle>
            {panel}
          </SheetContent>
        </Sheet>
      )}
    </div>
  );
}

/** The shared inspector: the same panel for a paper, researcher, journal or institution, whichever view it was picked in. */
function DetailPanel({ network, projectId, papers, id, onSelect }: { network: ProjectNetwork; projectId: number; papers: SavedPaper[]; id: string; onSelect: (id: string) => void }) {
  const paper = network.papers.find((p) => p.id === id);
  const researcher = network.researchers.find((r) => r.id === id);
  const node = network.nodes.find((n) => n.id === id);
  const title = (pid: string) => network.papers.find((p) => p.id === pid)?.title ?? pid;
  const name = (rid: string) => network.researchers.find((r) => r.id === rid)?.name ?? rid;

  const linkList = (heading: string, ids: string[], label: (id: string) => string) =>
    ids.length > 0 && (
      <div>
        <h3 className="tabular mb-1 text-[12px] font-medium text-faint">{heading} · {ids.length}</h3>
        <ul className="flex flex-col">
          {ids.map((x) => (
            <li key={x}>
              <button type="button" onClick={() => onSelect(x)} className="w-full truncate rounded-sm py-1 text-left text-[13px] hover:text-primary">{label(x)}</button>
            </li>
          ))}
        </ul>
      </div>
    );

  if (paper) {
    const saved = paper.entry_id !== null && papers.some((p) => p.id === paper.entry_id);
    return (
      <div className="flex flex-col gap-4 p-5">
        <div>
          <p className="text-[12px] text-faint">{saved ? `${paperNumber(papers, paper.entry_id!)} · ` : ""}{ROLE_TEXT[paper.role]}</p>
          <h2 className="mt-1 text-[16px] font-semibold leading-[1.35]">{paper.title}</h2>
          <p className="mt-1.5 text-[12.5px] text-muted-foreground">{[paper.journal, paper.year].filter(Boolean).join(" · ")}</p>
          <p className="tabular text-[12.5px] text-muted-foreground">Cited {paper.cited_by_count} times in OpenAlex</p>
          {paper.doi && (
            <Button asChild size="sm" variant="outline" className="mt-3">
              <a href={`https://doi.org/${paper.doi}`} target="_blank" rel="noreferrer">Open source <ExternalLink aria-hidden /></a>
            </Button>
          )}
        </div>
        {linkList("Authors", paper.authors.map((a) => a.id), (aid) => paper.authors.find((a) => a.id === aid)?.name ?? aid)}
        {linkList("Cites, in this network", paper.cites_in_network, title)}
        {linkList("Cited by, in this network", paper.cited_by_in_network, title)}
      </div>
    );
  }

  if (researcher) return <ResearcherPanel projectId={projectId} researcher={researcher} title={title} name={name} linkList={linkList} />;

  if (node) {
    const linked = network.edges.filter((e) => e.source === id || e.target === id).map((e) => (e.source === id ? e.target : e.source));
    return (
      <div className="flex flex-col gap-4 p-5">
        <div>
          <p className="text-[12px] text-faint">{TYPE_TEXT[node.type]}{node.country && ` · ${node.country}`}</p>
          <h2 className="mt-1 text-[16px] font-semibold leading-[1.35]">{node.label}</h2>
          {node.url && <Button asChild size="sm" variant="outline" className="mt-3"><a href={node.url} target="_blank" rel="noreferrer">Open record <ExternalLink aria-hidden /></a></Button>}
        </div>
        {linkList("Connected in this network", [...new Set(linked)], (x) => network.nodes.find((n) => n.id === x)?.label ?? x)}
      </div>
    );
  }
  return null;
}

function ResearcherPanel({ projectId, researcher, title, name, linkList }: {
  projectId: number;
  researcher: ProjectNetwork["researchers"][number];
  title: (id: string) => string;
  name: (id: string) => string;
  linkList: (heading: string, ids: string[], label: (id: string) => string) => React.ReactNode;
}) {
  const [profile, setProfile] = useState<ResearcherProfile | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    api.researcher(projectId, researcher.id)
      .then((p) => alive && setProfile(p))
      .catch((err) => alive && setFailed(err instanceof ApiError ? err.message : "The full profile could not be loaded."));
    return () => {
      alive = false;
    };
  }, [projectId, researcher.id]);

  return (
    <div className="flex flex-col gap-4 p-5">
      <div>
        <p className="text-[12px] text-faint">Researcher</p>
        <h2 className="mt-1 text-[16px] font-semibold leading-[1.35]">{researcher.name}</h2>
        <p className="mt-1 text-[12.5px] text-muted-foreground">{researcher.institutions.join(" · ") || "Institution not listed in OpenAlex"}</p>
        {researcher.orcid && (
          <Button asChild size="sm" variant="outline" className="mt-3">
            <a href={researcher.orcid.startsWith("http") ? researcher.orcid : `https://orcid.org/${researcher.orcid}`} target="_blank" rel="noreferrer">ORCID profile <ExternalLink aria-hidden /></a>
          </Button>
        )}
      </div>
      {profile ? (
        <dl className="grid grid-cols-3 rounded-md border text-center">
          {[["Works", profile.works_count], ["Citations", profile.cited_by_count], ["h-index", profile.h_index ?? "—"]].map(([label, value], i) => (
            <div key={label} className={cn("px-2 py-2", i > 0 && "border-l")}>
              <dt className="text-[11.5px] text-faint">{label}</dt>
              <dd className="tabular text-[15px] font-semibold">{value}</dd>
            </div>
          ))}
        </dl>
      ) : failed ? (
        <p className="text-[12.5px] text-muted-foreground">{failed}</p>
      ) : (
        <Skeleton className="h-14 w-full" />
      )}
      <p className="text-[11.5px] text-faint">Counts are from OpenAlex for the whole of their work, not only this project.</p>
      {linkList("Papers in this network", researcher.papers_in_network, title)}
      {linkList("Co-authors in this network", researcher.coauthors_in_network, name)}
      {profile && profile.top_works.length > 0 && (
        <div>
          <h3 className="mb-1 text-[12px] font-medium text-faint">Most-cited work</h3>
          <ul className="flex flex-col gap-1.5">
            {profile.top_works.slice(0, 5).map((w) => (
              <li key={w.id} className="text-[13px] leading-[1.4]">
                {w.title} <span className="tabular text-faint">· {w.year ?? "—"} · cited {w.cited_by_count}×</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
