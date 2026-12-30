"use client";

import { ArrowUp, CircleAlert } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Certainty } from "@/components/search/certainty";
import { useWide } from "@/hooks/use-wide";
import { Findings } from "@/components/search/findings";
import { PaperDetail } from "@/components/search/paper-detail";
import { PaperList } from "@/components/search/paper-list";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, streamResearch } from "@/lib/api";
import type { EvidenceLevel, ResearchResponse } from "@/lib/types";
import { cn } from "@/lib/utils";

type Phase = "idle" | "searching" | "papers" | "answering" | "done" | "error";

const EXAMPLES = [
  "Does vitamin D supplementation reduce falls in older adults?",
  "Is cognitive behavioural therapy effective for insomnia?",
  "Does exercise improve pain and function in knee osteoarthritis?",
];

const STRENGTH: { label: string; min: number; level: EvidenceLevel | null }[] = [
  { label: "All evidence", min: 0, level: null },
  { label: "Other study and stronger", min: 2, level: "other study" },
  { label: "Randomized trial and stronger", min: 3, level: "randomized trial" },
  { label: "Systematic reviews only", min: 4, level: "systematic review or meta-analysis" },
];

function SearchScreen() {
  const params = useSearchParams();
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const [question, setQuestion] = useState("");
  const [asked, setAsked] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [result, setResult] = useState<Partial<ResearchResponse>>({});
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [minScore, setMinScore] = useState(0);
  const [sheetOpen, setSheetOpen] = useState(false);
  const wide = useWide();

  const papers = useMemo(() => result.papers ?? [], [result.papers]);
  const evidence = result.evidence ?? {};
  const synthesis = result.synthesis ?? null;
  const numbers = useMemo(() => new Map(papers.map((p, i) => [p.id, `P${String(i + 1).padStart(2, "0")}`])), [papers]);
  const number = useCallback((id: string) => numbers.get(id) ?? "P??", [numbers]);
  const selected = papers.find((p) => p.id === selectedId) ?? null;

  useEffect(() => {
    if (params.get("focus")) inputRef.current?.focus();
  }, [params]);

  const run = useCallback(async (text: string) => {
    const q = text.trim();
    if (q.length < 3) {
      setError("Please write a question of at least three characters.");
      return;
    }
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setAsked(q);
    setPhase("searching");
    setResult({});
    setError(null);
    setSelectedId(null);
    try {
      for await (const event of streamResearch(q, controller.signal)) {
        if (event.stage === "error") throw new ApiError(500, event.data.detail ?? "The search stopped unexpectedly.");
        if (event.stage === "papers" && event.data.all_providers_failed) {
          setResult(event.data);
          setPhase("error");
          setError("PubMed and Crossref could not be reached, so no papers were found. Please try again in a moment.");
          return;
        }
        setResult((current) => ({ ...current, ...event.data }));
        if (event.stage === "papers") {
          setPhase("papers");
          setSelectedId(event.data.papers?.[0]?.id ?? null);
        }
        if (event.stage === "synthesis_started") setPhase("answering");
        if (event.stage === "done") setPhase("done");
      }
    } catch (err) {
      if (controller.signal.aborted) return;
      setPhase("error");
      setError(err instanceof ApiError ? err.message : "The search failed. Please try again.");
    }
  }, []);

  // Keyboard: "/" to ask, j/k to move through papers. Ignored while typing.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "/") {
        event.preventDefault();
        inputRef.current?.focus();
      } else if ((event.key === "j" || event.key === "k") && papers.length) {
        const index = Math.max(0, papers.findIndex((p) => p.id === selectedId));
        const next = papers[Math.min(papers.length - 1, Math.max(0, index + (event.key === "j" ? 1 : -1)))];
        setSelectedId(next.id);
        document.querySelector(`[data-paper-row="${CSS.escape(next.id)}"]`)?.scrollIntoView({ block: "nearest" });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [papers, selectedId]);

  function select(id: string) {
    setSelectedId(id);
    if (!wide) setSheetOpen(true);
  }

  const providerNote = result.provider_status
    ? Object.entries(result.provider_status)
        .filter(([name]) => name === "pubmed" || name === "crossref")
        .map(([name, s]) => `${name === "pubmed" ? "PubMed" : "Crossref"} ${s.status === "ok" ? s.paper_count : "unavailable"}`)
        .join(" · ")
    : "";

  return (
    <div className="flex h-full">
      <section className="@container flex min-w-0 flex-1 flex-col bg-card">
        <header className="hidden h-11 shrink-0 items-center justify-between border-b px-4 md:flex">
          <h1 className="text-[13px] font-medium">Search</h1>
          {providerNote && <p className="tabular text-[12px] text-faint">{providerNote}</p>}
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto">
          <form
            className="p-4"
            onSubmit={(e) => {
              e.preventDefault();
              void run(question);
            }}
          >
            <label htmlFor="question" className="sr-only">
              Research question
            </label>
            <div className="flex items-end gap-2 rounded-lg border border-input bg-background px-3 py-2 transition-colors focus-within:border-ring">
              <textarea
                id="question"
                ref={inputRef}
                rows={1}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void run(question);
                  }
                }}
                placeholder="Ask a research question, e.g. Does yoga reduce chronic low back pain?"
                maxLength={1000}
                className="field-sizing-content max-h-40 min-h-7 flex-1 resize-none bg-transparent py-0.5 text-[15.5px] leading-[1.45] outline-none placeholder:text-faint"
                aria-describedby={error ? "search-error" : undefined}
              />
              <Button type="submit" size="icon" className="size-8 shrink-0" aria-label="Search" disabled={!question.trim()}>
                <ArrowUp aria-hidden />
              </Button>
            </div>
            {error && (
              <p id="search-error" role="alert" className="mt-2 flex items-center gap-1.5 text-[13px] text-destructive">
                <CircleAlert className="size-4" aria-hidden /> {error}
              </p>
            )}
          </form>

          {phase === "idle" && (
            <div className="px-4 pb-8">
              <p className="max-w-[62ch] text-[13.5px] leading-[1.55] text-muted-foreground">
                PaperLens searches PubMed and Crossref, then writes a short answer in which every statement quotes the paper it rests on.
                The circles show how strong each study design is; statements that could not be checked are left out.
              </p>
              <h2 className="mt-6 text-[12px] font-medium text-faint">Try a question</h2>
              <ul className="mt-2 flex flex-col">
                {EXAMPLES.map((example) => (
                  <li key={example}>
                    <button
                      type="button"
                      onClick={() => {
                        setQuestion(example);
                        void run(example);
                      }}
                      className="w-full border-b py-2.5 text-left text-[13.5px] text-foreground hover:text-primary"
                    >
                      {example}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {phase === "searching" && (
            <div className="flex flex-col gap-2 px-4" role="status" aria-label="Searching PubMed and Crossref">
              <p className="text-[12.5px] text-faint">Searching PubMed and Crossref for “{asked}”…</p>
              {[0, 1, 2, 3, 4].map((i) => (
                <Skeleton key={i} className="h-9 w-full" />
              ))}
            </div>
          )}

          {phase !== "idle" && phase !== "searching" && (
            <div className="flex flex-col gap-4 pb-10">
              {(papers.length > 0 || synthesis || phase === "answering") && (
                <div className="px-4">
                  <Findings
                    synthesis={synthesis}
                    pending={phase === "answering"}
                    aiConfigured={phase === "answering" || synthesis !== null || phase !== "done"}
                    number={number}
                    minScore={minScore}
                    onSelectPaper={select}
                    onRetry={() => void run(asked)}
                  />
                </div>
              )}

              {papers.length > 0 ? (
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-2 px-4 pb-2">
                    <h2 className="tabular text-[12px] font-medium text-faint">Papers · {papers.length}</h2>
                    <div role="radiogroup" aria-label="Dim weaker evidence" className="flex rounded-md border border-input p-0.5">
                      {STRENGTH.map((option) => (
                        <button
                          key={option.min}
                          type="button"
                          role="radio"
                          aria-checked={minScore === option.min}
                          aria-label={option.label}
                          title={option.label}
                          onClick={() => setMinScore(option.min)}
                          className={cn(
                            "flex h-6 items-center rounded-[5px] px-2 text-[11.5px] text-muted-foreground hover:text-foreground",
                            minScore === option.min && "bg-accent text-foreground",
                          )}
                        >
                          {option.level ? <Certainty level={option.level} /> : "All"}
                        </button>
                      ))}
                    </div>
                  </div>
                  <PaperList papers={papers} evidence={evidence} selectedId={selectedId} minScore={minScore} onSelect={select} />
                </div>
              ) : (
                phase !== "error" && (
                  <p className="px-4 text-[13.5px] text-muted-foreground">No papers were found for this question. Try other words or a broader question.</p>
                )
              )}
            </div>
          )}
        </div>
      </section>

      {wide && (
        <aside aria-label="Selected paper" className="w-[360px] shrink-0 overflow-y-auto border-l bg-card">
          {selected ? (
            <PaperDetail paper={selected} number={number(selected.id)} evidence={evidence[selected.id]} claims={synthesis?.claims ?? []} />
          ) : (
            <p className="p-5 text-[13px] text-faint">Select a paper to see its details, evidence and abstract.</p>
          )}
        </aside>
      )}

      {!wide && (
        <Sheet open={sheetOpen && selected !== null} onOpenChange={setSheetOpen}>
          <SheetContent side="right" className="w-full overflow-y-auto bg-card p-0 sm:max-w-md">
            <SheetTitle className="sr-only">Selected paper</SheetTitle>
            {selected && <PaperDetail paper={selected} number={number(selected.id)} evidence={evidence[selected.id]} claims={synthesis?.claims ?? []} />}
          </SheetContent>
        </Sheet>
      )}
    </div>
  );
}

export default function SearchPage() {
  return (
    <Suspense>
      <SearchScreen />
    </Suspense>
  );
}
