"use client";

import { Certainty } from "@/components/search/certainty";
import { LEVEL_SCORE, levelOfPaper } from "@/lib/evidence";
import type { Evidence, Paper } from "@/lib/types";
import { cn } from "@/lib/utils";

interface Props {
  papers: Paper[];
  evidence: Record<string, Evidence>;
  selectedId: string | null;
  minScore: number;
  onSelect: (paperId: string) => void;
}

export function PaperList({ papers, evidence, selectedId, minScore, onSelect }: Props) {
  return (
    <ol aria-label="Papers" className="border-t">
      {papers.map((paper, index) => {
        const level = levelOfPaper(evidence[paper.id]);
        const design = evidence[paper.id]?.study_design.value;
        const selected = paper.id === selectedId;
        return (
          <li key={paper.id} className="settle">
            <button
              type="button"
              onClick={() => onSelect(paper.id)}
              aria-current={selected ? "true" : undefined}
              data-paper-row={paper.id}
              className={cn(
                "grid w-full grid-cols-[34px_1fr_auto] items-center gap-x-3 border-b px-4 py-2 text-left transition-[background-color,opacity] hover:bg-accent focus-visible:bg-accent @2xl:h-10 @2xl:grid-cols-[34px_1fr_176px_44px_44px] @2xl:py-0",
                selected && "bg-accent",
                LEVEL_SCORE[level] < minScore && "opacity-45",
              )}
            >
              <span className="tabular text-[12px] text-faint">P{String(index + 1).padStart(2, "0")}</span>
              <span className={cn("line-clamp-2 text-[13.5px] @2xl:line-clamp-1", selected && "font-medium")}>{paper.title}</span>
              <span className="hidden truncate text-[12px] text-muted-foreground @2xl:block">{design ? design.charAt(0).toUpperCase() + design.slice(1) : evidence[paper.id] ? "Design not found" : ""}</span>
              <span className="tabular hidden text-[12px] text-muted-foreground @2xl:block">{paper.publication_date?.slice(0, 4) ?? "—"}</span>
              <Certainty level={level} />
            </button>
          </li>
        );
      })}
    </ol>
  );
}
