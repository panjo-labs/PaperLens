// Small pieces shared by the project tabs.

import { CircleAlert, RotateCcw } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import type { Cell, SavedPaper, SourceSpan } from "@/lib/types";
import { cn } from "@/lib/utils";

/** "P03": a paper's number inside the project, in the order papers were added. Used on every tab. */
export function paperNumber(papers: SavedPaper[], entryId: number): string {
  const index = papers.findIndex((p) => p.id === entryId);
  return `P${String(index + 1).padStart(2, "0")}`;
}

export function NoPapers() {
  return (
    <div className="flex h-full items-center justify-center p-6 text-center">
      <div className="max-w-sm">
        <h2 className="text-[15px] font-semibold">No papers in this project yet</h2>
        <p className="mt-2 text-[13.5px] leading-[1.55] text-muted-foreground">
          Run a search and use “Save to project” on the papers you want to keep.
        </p>
        <Button asChild size="sm" className="mt-4"><Link href="/?focus=1">Start a search</Link></Button>
      </div>
    </div>
  );
}

export function TabError({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="m-4 flex flex-wrap items-center gap-3 rounded-lg border border-destructive/40 px-4 py-3 text-[13px]">
      <CircleAlert className="size-4 text-destructive" aria-hidden />
      <span className="flex-1">{message}</span>
      {onRetry && <Button size="sm" variant="outline" onClick={onRetry}><RotateCcw aria-hidden /> Try again</Button>}
    </div>
  );
}

/** The paper's own words, with the thin certainty rule used for quotes everywhere. */
export function Quote({ span, className }: { span: SourceSpan | { text: string }; className?: string }) {
  return (
    <blockquote className={cn("border-l border-certainty pl-3 text-[13px] leading-[1.5] text-muted-foreground", className)}>
      “{span.text}”
    </blockquote>
  );
}

/** Honest absence: the abstract did not say, which is not the same as "the study did not do it". */
export function NotFound() {
  return <span className="text-[13px] italic text-faint">Not found in the abstract</span>;
}

export function TabIntro({ children }: { children: React.ReactNode }) {
  return <p className="max-w-[72ch] text-[13px] leading-[1.55] text-muted-foreground">{children}</p>;
}

/** One extracted value with the sentence(s) it came from, or an honest "not found". */
export function CellView({ cell }: { cell: Cell | undefined }) {
  if (!cell || cell.status === "unavailable" || !cell.value) return <NotFound />;
  const quotes = cell.quotes.length ? cell.quotes : cell.quote ? [cell.quote] : [];
  return (
    <div>
      <p className="text-[13px] leading-[1.5]">{cell.value.charAt(0).toUpperCase() + cell.value.slice(1)}</p>
      {quotes.length > 0 && (
        <details className="mt-1">
          <summary className="cursor-pointer select-none text-[11.5px] text-faint hover:text-foreground">
            {quotes.length === 1 ? "Source sentence" : `${quotes.length} source sentences`}
            {cell.status === "inferred" && " · taken from the title"}
          </summary>
          <div className="mt-1.5 flex flex-col gap-1.5">
            {quotes.map((q, i) => <Quote key={i} span={q} className="text-[12.5px]" />)}
          </div>
        </details>
      )}
    </div>
  );
}
