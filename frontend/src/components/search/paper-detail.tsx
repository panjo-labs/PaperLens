"use client";

import { ExternalLink } from "lucide-react";

import { Certainty } from "@/components/search/certainty";
import { SaveToProject } from "@/components/search/save-to-project";
import { LEVEL_LABEL, fieldText, levelOfPaper } from "@/lib/evidence";
import type { Claim, Evidence, Paper } from "@/lib/types";

const FIELDS = [
  ["Population", "population"],
  ["Intervention", "intervention"],
  ["Comparator", "comparator"],
  ["Outcomes", "outcomes"],
  ["Sample", "sample_size"],
] as const;

/** The abstract, with every sentence the answer quoted from this paper marked where it really is. */
function Abstract({ text, quotes }: { text: string; quotes: { start: number; end: number }[] }) {
  const spans = quotes.filter((q) => q.end > q.start).sort((a, b) => a.start - b.start);
  const parts: React.ReactNode[] = [];
  let at = 0;
  for (const { start, end } of spans) {
    if (start < at) continue; // overlapping quotes: keep the first
    parts.push(text.slice(at, start));
    parts.push(
      <mark key={start} className="rounded-[2px] bg-certainty-wash px-0.5 text-foreground">
        {text.slice(start, end)}
      </mark>,
    );
    at = end;
  }
  parts.push(text.slice(at));
  return <p className="whitespace-pre-line text-[13px] leading-[1.6] text-muted-foreground">{parts}</p>;
}

export function PaperDetail({ paper, number, evidence, claims }: { paper: Paper; number: string; evidence?: Evidence; claims: Claim[] }) {
  const level = levelOfPaper(evidence);
  const quotes = claims
    .flatMap((c) => c.sources)
    .filter((s) => s.paper_id === paper.id && s.quote.origin === "abstract" && s.quote.start !== null && s.quote.end !== null)
    .map((s) => ({ start: s.quote.start as number, end: s.quote.end as number }));
  const authors = paper.authors.length > 3 ? `${paper.authors.slice(0, 3).join(", ")} et al.` : paper.authors.join(", ");
  const link = paper.doi ? `https://doi.org/${paper.doi}` : paper.url;

  return (
    <article aria-labelledby="detail-title" className="flex flex-col gap-4 p-5">
      <div>
        <p className="tabular text-[12px] text-faint">
          {number} · {paper.source === "pubmed" ? "PubMed" : paper.source === "crossref" ? "Crossref" : paper.source}
        </p>
        <h2 id="detail-title" className="mt-1.5 text-[16px] font-semibold leading-snug tracking-[-0.01em] [text-wrap:balance]">
          {paper.title}
        </h2>
        {authors && <p className="mt-1.5 text-[12.5px] text-muted-foreground">{authors}</p>}
        <p className="tabular mt-0.5 text-[12.5px] text-muted-foreground">{[paper.journal, paper.publication_date?.slice(0, 4)].filter(Boolean).join(" · ")}</p>
      </div>

      <div className="flex items-center gap-2">
        <Certainty level={level} size="lg" />
        <span className="text-[12.5px] text-muted-foreground">{LEVEL_LABEL[level]}</span>
      </div>

      <div className="flex flex-wrap gap-2">
        <SaveToProject paper={paper} />
        {link && (
          <a
            href={link}
            target="_blank"
            rel="noreferrer"
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-input px-3 text-[13px] text-foreground hover:bg-accent"
          >
            Open source <ExternalLink className="size-3.5" aria-hidden />
          </a>
        )}
      </div>

      <dl className="grid grid-cols-[96px_1fr] gap-x-3 gap-y-2 border-t pt-4 text-[12.5px]">
        {FIELDS.map(([label, field]) => {
          const value = fieldText(evidence, field);
          return (
            <div key={field} className="contents">
              <dt className="text-faint">{label}</dt>
              <dd className={value ? "text-foreground" : "text-faint italic"}>{value ?? "Not found in the abstract"}</dd>
            </div>
          );
        })}
      </dl>

      <section aria-labelledby="abstract-title" className="border-t pt-4">
        <h3 id="abstract-title" className="mb-2 text-[12px] font-medium text-faint">
          Abstract{quotes.length > 0 && " · quoted passages marked"}
        </h3>
        {paper.abstract ? <Abstract text={paper.abstract} quotes={quotes} /> : <p className="text-[13px] italic text-faint">This paper has no abstract in PubMed or Crossref.</p>}
      </section>
    </article>
  );
}
