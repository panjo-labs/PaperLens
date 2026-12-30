"use client";

import { Check, Copy, Download } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { NoPapers, TabError, TabIntro, paperNumber } from "@/components/project/shared";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, api, downloadCitations } from "@/lib/api";
import type { Citation, SavedPaper } from "@/lib/types";
import { cn } from "@/lib/utils";

type Style = "apa" | "vancouver";
const STYLES: { key: Style; label: string }[] = [
  { key: "apa", label: "APA 7" },
  { key: "vancouver", label: "Vancouver" },
];

export function CitationsTab({ projectId, papers }: { projectId: number; papers: SavedPaper[] }) {
  const [style, setStyle] = useState<Style>("apa");
  const [loaded, setLoaded] = useState<{ style: Style; list: Citation[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<number | "all" | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    api
      .citations(projectId, style)
      .then((list) => alive && (setLoaded({ style, list }), setError(null)))
      .catch((err) => alive && setError(err instanceof ApiError ? err.message : "The references could not be loaded."));
    return () => {
      alive = false;
    };
  }, [projectId, style, attempt]);

  if (papers.length === 0) return <NoPapers />;

  // Vancouver numbers references in order; APA sorts them by first author.
  const list = loaded?.style === style ? loaded.list : null;
  const ordered = list && (style === "apa" ? [...list].sort((a, b) => a.text.localeCompare(b.text)) : list);

  async function copy(text: string, key: number | "all") {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(key);
      setTimeout(() => setCopied(null), 1600);
    } catch {
      toast.error("Copying is blocked in this browser. Select the text and copy it instead.");
    }
  }

  async function exportAs(format: "bibtex" | "ris") {
    try {
      await downloadCitations(projectId, format);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "The file could not be exported.");
    }
  }

  const allText = ordered?.map((c, i) => (style === "vancouver" ? `${i + 1}. ${c.text}` : c.text)).join("\n\n") ?? "";

  return (
    <div className="h-full overflow-y-auto bg-card">
      <div className="mx-auto flex max-w-[880px] flex-col gap-4 p-4 pb-10">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div role="radiogroup" aria-label="Citation style" className="flex rounded-md border border-input p-0.5">
            {STYLES.map((s) => (
              <button
                key={s.key}
                type="button"
                role="radio"
                aria-checked={style === s.key}
                onClick={() => setStyle(s.key)}
                className={cn("h-7 rounded-[5px] px-3 text-[12.5px] text-muted-foreground hover:text-foreground", style === s.key && "bg-accent font-medium text-foreground")}
              >
                {s.label}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" disabled={!ordered} onClick={() => void copy(allText, "all")}>
              {copied === "all" ? <Check aria-hidden /> : <Copy aria-hidden />} {copied === "all" ? "Copied" : "Copy all"}
            </Button>
            <Button size="sm" variant="outline" onClick={() => void exportAs("bibtex")}><Download aria-hidden /> BibTeX</Button>
            <Button size="sm" variant="outline" onClick={() => void exportAs("ris")}><Download aria-hidden /> RIS</Button>
          </div>
        </div>
        <TabIntro>
          References are built from the PubMed and Crossref records. Check them against the paper before you submit: records can miss pages
          or issue numbers. BibTeX works with LaTeX; RIS imports into Zotero, Mendeley and EndNote.
        </TabIntro>

        {error && <TabError message={error} onRetry={() => setAttempt((n) => n + 1)} />}
        {!ordered && !error && (
          <div className="flex flex-col gap-3" role="status" aria-label="Loading references">
            {[0, 1, 2].map((i) => <Skeleton key={i} className="h-12 w-full" />)}
          </div>
        )}

        {ordered && (
          <ol aria-label={`References, ${STYLES.find((s) => s.key === style)!.label}`} className="rounded-lg border">
            {ordered.map((c, i) => (
              <li key={c.entry_id} className="group flex gap-3 border-b px-4 py-3 last:border-b-0">
                <span className="tabular w-8 shrink-0 pt-px text-[12px] text-faint">{style === "vancouver" ? `${i + 1}.` : paperNumber(papers, c.entry_id)}</span>
                {/* The backend escapes the text and adds only <i> for the journal, so this markup is safe to render. */}
                <p className="min-w-0 flex-1 text-[13.5px] leading-[1.6] [overflow-wrap:anywhere]" dangerouslySetInnerHTML={{ __html: c.html }} />
                <Button
                  size="icon"
                  variant="ghost"
                  className="size-7 shrink-0"
                  aria-label={`Copy reference ${paperNumber(papers, c.entry_id)}`}
                  onClick={() => void copy(style === "vancouver" ? `${i + 1}. ${c.text}` : c.text, c.entry_id)}
                >
                  {copied === c.entry_id ? <Check aria-hidden /> : <Copy aria-hidden />}
                </Button>
              </li>
            ))}
          </ol>
        )}
      </div>
    </div>
  );
}
