"use client";

import { useEffect, useState } from "react";

import { CellView, NoPapers, Quote, TabError, TabIntro, paperNumber } from "@/components/project/shared";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, api } from "@/lib/api";
import type { EvidenceMap, SavedPaper } from "@/lib/types";

const GAP_KINDS = [
  { key: "limitation", label: "Limitations the authors name" },
  { key: "future research", label: "Further research the authors call for" },
  { key: "uncertainty", label: "Uncertainties the authors state" },
] as const;
const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export function EvidenceMapTab({ projectId, papers }: { projectId: number; papers: SavedPaper[] }) {
  const [map, setMap] = useState<EvidenceMap | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    api
      .evidenceMap(projectId)
      .then((m) => alive && (setMap(m), setError(null)))
      .catch((err) => alive && setError(err instanceof ApiError ? err.message : "The evidence map could not be built."));
    return () => {
      alive = false;
    };
  }, [projectId, attempt, papers.length]);

  if (papers.length === 0) return <NoPapers />;
  if (error) return <TabError message={error} onRetry={() => setAttempt((n) => n + 1)} />;
  if (!map) {
    return (
      <div className="flex flex-col gap-3 p-4" role="status" aria-label="Building the evidence map">
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  }

  const num = (entryId: number) => paperNumber(papers, entryId);
  const dims = map.dimensions.filter((d) => d !== "evidence level"); // the design already shows the level

  return (
    <div className="h-full overflow-y-auto bg-card">
      <div className="flex flex-col gap-5 p-4 pb-10">
        <TabIntro>
          What your saved papers studied, side by side, so you can spot gaps yourself. Everything here is pulled from the abstracts by
          code, with no AI. “Not found in the abstract” means the abstract does not say; the full paper may.
        </TabIntro>

        <section aria-labelledby="coverage" className="rounded-lg border">
          <h2 id="coverage" className="border-b px-4 py-2 text-[13px] font-semibold">Coverage</h2>
          <dl className="divide-y">
            {map.coverage.filter((c) => c.dimension !== "evidence level").map((c) => (
              <div key={c.dimension} className="grid gap-2 px-4 py-3 md:grid-cols-[150px_minmax(0,1fr)]">
                <dt className="text-[12.5px] font-medium">{capital(c.dimension)}</dt>
                <dd className="flex flex-col gap-1.5">
                  {c.values.length === 0 && <span className="text-[13px] text-muted-foreground">Not found in any abstract.</span>}
                  <ul className="flex flex-wrap gap-1.5">
                    {c.values.map((v) => (
                      <li key={v.value} className="rounded-sm border px-2 py-0.5 text-[12.5px]">
                        {capital(v.value)} <span className="tabular text-faint">· {v.entry_ids.map(num).join(" ")}</span>
                      </li>
                    ))}
                  </ul>
                  {c.not_found.length > 0 && (
                    <span className="tabular text-[12px] text-faint">Not found in the abstract of {c.not_found.map(num).join(" ")}</span>
                  )}
                </dd>
              </div>
            ))}
          </dl>
        </section>

        <section aria-labelledby="extraction" className="rounded-lg border">
          <h2 id="extraction" className="border-b px-4 py-2 text-[13px] font-semibold">Paper by paper</h2>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] border-collapse text-left">
              <caption className="sr-only">What each saved paper studied</caption>
              <thead>
                <tr className="border-b">
                  <th scope="col" className="sticky left-0 z-10 w-56 bg-card px-3 py-2 text-[12px] font-medium text-faint">Paper</th>
                  {dims.map((d) => <th key={d} scope="col" className="px-3 py-2 text-[12px] font-medium text-faint">{capital(d)}</th>)}
                </tr>
              </thead>
              <tbody>
                {map.rows.map((row) => (
                  <tr key={row.entry_id} className="border-b last:border-b-0">
                    <th scope="row" className="sticky left-0 z-10 bg-card px-3 py-2.5 align-top">
                      <span className="tabular text-[12px] font-medium text-faint">{num(row.entry_id)}{row.year && ` · ${row.year}`}</span>
                      <span className="mt-0.5 line-clamp-3 text-[12.5px] font-medium leading-[1.4]">{row.title}</span>
                      {!row.has_abstract && <span className="mt-1 block text-[11.5px] text-warning">No abstract to read from</span>}
                    </th>
                    {dims.map((d) => <td key={d} className="min-w-40 px-3 py-2.5 align-top"><CellView cell={row.cells[d]} /></td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section aria-labelledby="gaps" className="rounded-lg border">
          <h2 id="gaps" className="border-b px-4 py-2 text-[13px] font-semibold">Gaps the authors state</h2>
          {map.stated_gaps.length === 0 ? (
            <p className="px-4 py-4 text-[13px] text-muted-foreground">No abstract in this project names a limitation or a need for further research. The full papers may.</p>
          ) : (
            <div className="flex flex-col gap-4 p-4">
              {GAP_KINDS.map((kind) => {
                const gaps = map.stated_gaps.filter((g) => g.kind === kind.key);
                if (gaps.length === 0) return null;
                return (
                  <div key={kind.key}>
                    <h3 className="mb-2 text-[12.5px] font-medium">{kind.label}</h3>
                    <ul className="flex flex-col gap-2">
                      {gaps.map((g, i) => (
                        <li key={i} className="flex gap-3">
                          <span className="tabular w-8 shrink-0 pt-0.5 text-[12px] font-medium">{num(g.entry_id)}</span>
                          <Quote span={g} className="flex-1" />
                        </li>
                      ))}
                    </ul>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {map.notes.length > 0 && (
          <ul className="flex list-disc flex-col gap-1 pl-5 text-[12.5px] text-muted-foreground">
            {map.notes.map((n) => <li key={n}>{n}</li>)}
          </ul>
        )}
      </div>
    </div>
  );
}
