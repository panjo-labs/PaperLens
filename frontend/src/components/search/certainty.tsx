import { LEVEL_LABEL, LEVEL_SCORE } from "@/lib/evidence";
import type { EvidenceLevel } from "@/lib/types";
import { cn } from "@/lib/utils";

/** The signature mark: four circles, filled by study design. Screen readers hear the level in words. */
export function Certainty({ level, size = "sm", className }: { level: EvidenceLevel; size?: "sm" | "lg"; className?: string }) {
  const score = LEVEL_SCORE[level];
  return (
    <span className={cn("inline-flex items-center", size === "lg" ? "gap-1" : "gap-[3px]", className)} title={LEVEL_LABEL[level]}>
      <span className="sr-only">{`Evidence level: ${LEVEL_LABEL[level]} (${score} of 4)`}</span>
      {[0, 1, 2, 3].map((i) => (
        <span
          key={i}
          aria-hidden
          className={cn("rounded-full", size === "lg" ? "size-2.5" : "size-[7px]", i < score ? "bg-certainty" : "bg-certainty-off")}
        />
      ))}
    </span>
  );
}
