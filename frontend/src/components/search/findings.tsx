"use client";

import { CircleAlert, CircleSlash, RotateCcw } from "lucide-react";

import { Certainty } from "@/components/search/certainty";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { LEVEL_LABEL, LEVEL_SCORE, claimKindLabel } from "@/lib/evidence";
import type { Claim, EvidenceLevel, Synthesis } from "@/lib/types";
import { cn } from "@/lib/utils";

interface Props {
  synthesis: Synthesis | null;
  pending: boolean; // the answer is being written and checked
  aiConfigured: boolean;
  number: (paperId: string) => string; // "P03"
  minScore: number; // statements below this evidence level are dimmed
  onSelectPaper?: (paperId: string) => void; // without it, paper numbers are plain text
  onRetry: () => void;
}

function strongest(claims: Claim[]): EvidenceLevel {
  return claims.reduce<EvidenceLevel>((best, c) => (LEVEL_SCORE[c.evidence_level] > LEVEL_SCORE[best] ? c.evidence_level : best), "not stated");
}

function Statement({ claim, number, dimmed, onSelectPaper }: { claim: Claim; number: Props["number"]; dimmed: boolean; onSelectPaper: Props["onSelectPaper"] }) {
  const interpretation = claim.kind === "inference";
  return (
    <li className={cn("settle py-3 transition-opacity first:pt-0", dimmed && "opacity-45")}>
      <p className="text-[14.5px] leading-[1.5]">{claim.text}</p>
      <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-faint">
        <Certainty level={claim.evidence_level} />
        <span>{LEVEL_LABEL[claim.evidence_level]}</span>
        <span aria-hidden>·</span>
        <span className={cn(interpretation && "rounded-sm bg-warning-wash px-1.5 py-px font-medium text-warning")}>{claimKindLabel(claim)}</span>
      </p>
      <ul className="mt-2 flex flex-col gap-1.5">
        {claim.sources.map((source, i) => (
          <li key={i} className="flex items-start gap-2.5 border-l border-certainty pl-3 text-[13px] leading-[1.5] text-muted-foreground">
            <span className="flex-1">“{source.quote.text}”</span>
            {onSelectPaper ? (
              <button
                type="button"
                onClick={() => onSelectPaper(source.paper_id)}
                className="tabular shrink-0 rounded-sm px-1 text-[12px] font-medium text-foreground underline decoration-input underline-offset-2 hover:decoration-foreground"
                aria-label={`Open paper ${number(source.paper_id)}`}
              >
                {number(source.paper_id)}
              </button>
            ) : (
              <span className="tabular shrink-0 px-1 text-[12px] font-medium text-foreground">{number(source.paper_id)}</span>
            )}
          </li>
        ))}
      </ul>
    </li>
  );
}

export function Findings({ synthesis, pending, aiConfigured, number, minScore, onSelectPaper, onRetry }: Props) {
  if (pending) {
    return (
      <section aria-labelledby="findings-title" aria-busy className="rounded-lg border bg-card p-4">
        <h2 id="findings-title" className="text-[13px] font-semibold">Summary of findings</h2>
        <p className="mt-1 text-[12.5px] text-faint" role="status">Writing an answer and checking every statement against its quote…</p>
        <div className="mt-4 flex flex-col gap-2.5" aria-hidden>
          <Skeleton className="h-3.5 w-[86%]" />
          <Skeleton className="h-3.5 w-[64%]" />
          <Skeleton className="ml-3 h-3 w-[78%]" />
        </div>
      </section>
    );
  }

  if (!synthesis) {
    if (aiConfigured) return null;
    return (
      <section aria-labelledby="findings-title" className="rounded-lg border bg-card p-4">
        <h2 id="findings-title" className="text-[13px] font-semibold">Summary of findings</h2>
        <p className="mt-1 text-[13px] text-muted-foreground">AI answers are turned off on this server. The papers and their extracted evidence are below.</p>
      </section>
    );
  }

  if (synthesis.status !== "answered") {
    const unavailable = synthesis.status === "unavailable";
    const Icon = unavailable ? CircleAlert : CircleSlash;
    return (
      <section aria-labelledby="findings-title" className="rounded-lg border border-warning/40 bg-warning-wash p-4" role="status">
        <h2 id="findings-title" className="flex items-center gap-2 text-[14px] font-semibold text-warning">
          <Icon className="size-4" aria-hidden />
          {unavailable ? "No checked answer right now" : "Not enough evidence to answer"}
        </h2>
        <ul className="mt-2 flex list-disc flex-col gap-1 pl-5 text-[13px] leading-[1.5] text-foreground">
          {synthesis.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
        {synthesis.claims.length > 0 && (
          <ul className="mt-3 divide-y border-t pt-3">
            {synthesis.claims.map((claim, i) => (
              <Statement key={i} claim={claim} number={number} dimmed={false} onSelectPaper={onSelectPaper} />
            ))}
          </ul>
        )}
        {unavailable && (
          <Button variant="outline" size="sm" className="mt-3" onClick={onRetry}>
            <RotateCcw aria-hidden /> Try again
          </Button>
        )}
      </section>
    );
  }

  const level = strongest(synthesis.claims);
  const papersCited = new Set(synthesis.claims.flatMap((c) => c.sources.map((s) => s.paper_id))).size;
  return (
    <section aria-labelledby="findings-title" className="settle grid rounded-lg border bg-card @3xl:grid-cols-[1fr_210px]">
      <div className="p-4 @3xl:border-r">
        <h2 id="findings-title" className="text-[13px] font-semibold">Summary of findings</h2>
        <ol className="mt-3 divide-y">
          {synthesis.claims.map((claim, i) => (
            <Statement key={i} claim={claim} number={number} dimmed={LEVEL_SCORE[claim.evidence_level] < minScore} onSelectPaper={onSelectPaper} />
          ))}
        </ol>
        <details className="group mt-3 border-t pt-3 text-[12.5px] text-muted-foreground">
          <summary className="cursor-pointer select-none text-faint hover:text-foreground">How this answer was checked</summary>
          <ul className="mt-2 flex list-disc flex-col gap-1 pl-5 leading-[1.5]">
            {synthesis.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </details>
      </div>
      <div className="border-t p-4 @3xl:border-t-0">
        <h3 className="text-[12px] font-medium text-faint">Strongest evidence cited</h3>
        <Certainty level={level} size="lg" className="mt-2" />
        <p className="mt-1.5 text-[12.5px] text-muted-foreground">{LEVEL_LABEL[level]}</p>
        <p className="tabular mt-3 text-[12px] text-faint">
          {synthesis.claims.length} {synthesis.claims.length === 1 ? "statement" : "statements"} from {papersCited} {papersCited === 1 ? "paper" : "papers"}
        </p>
      </div>
    </section>
  );
}
