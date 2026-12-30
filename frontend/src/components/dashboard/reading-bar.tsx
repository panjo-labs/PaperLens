"use client";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { PaperStatus } from "@/lib/types";

// One grey ramp, light to dark, for reading progress. Colour stays reserved for evidence strength,
// and the counts are always given in text too, so the bar is never the only way to read them.
export const STATUS_STEPS: { key: PaperStatus; label: string; className: string }[] = [
  { key: "to_read", label: "To read", className: "bg-progress-1" },
  { key: "reading", label: "Reading", className: "bg-progress-2" },
  { key: "done", label: "Done", className: "bg-progress-3" },
];

export function ReadingLegend() {
  return (
    <ul className="flex items-center gap-3 text-[12px] text-muted-foreground" aria-label="Bar legend">
      {STATUS_STEPS.map((step) => (
        <li key={step.key} className="flex items-center gap-1.5">
          <span className={`size-2 rounded-[2px] ${step.className}`} aria-hidden />
          {step.label}
        </li>
      ))}
    </ul>
  );
}

/** A stacked bar of a project's papers by status, with a 2px gap between segments and a tooltip on each. */
export function ReadingBar({ counts }: { counts: Record<PaperStatus, number> }) {
  const total = counts.to_read + counts.reading + counts.done;
  if (total === 0) return <div className="h-2 rounded-full bg-accent" aria-hidden />;
  return (
    <div className="flex h-2 gap-0.5" aria-hidden>
      {STATUS_STEPS.filter((step) => counts[step.key] > 0).map((step) => (
        <Tooltip key={step.key}>
          <TooltipTrigger asChild>
            {/* The trigger is taller than the bar so it is easy to hover. */}
            <span className="-my-1.5 flex py-1.5" style={{ flexGrow: counts[step.key], flexBasis: 0 }}>
              <span className={`h-2 w-full rounded-[2px] ${step.className}`} />
            </span>
          </TooltipTrigger>
          <TooltipContent className="tabular">
            {step.label}: {counts[step.key]} of {total}
          </TooltipContent>
        </Tooltip>
      ))}
    </div>
  );
}
