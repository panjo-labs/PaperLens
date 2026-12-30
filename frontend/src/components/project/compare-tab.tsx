"use client";

import { GitCompareArrows } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { CellView, NoPapers, Quote, TabError, TabIntro, paperNumber } from "@/components/project/shared";
import { Findings } from "@/components/search/findings";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, api } from "@/lib/api";
import type { Comparison, SavedPaper } from "@/lib/types";

const GROUPS = [
  { key: "parameters", label: "What was studied" },
  { key: "results", label: "What was found" },
  { key: "limitations", label: "Limitations" },
] as const;
// Says exactly what the row holds: only sentences in which the authors name a limitation (uncertainties and calls for
// further research are listed separately, under "What the authors say is missing").
const ROW_LABEL: Record<string, string> = { limitations: "Limitations the authors name" };
const GAP_LABEL = { limitation: "Limitation", "future research": "Further research needed", uncertainty: "Uncertainty" } as const;

export function CompareTab({ papers, initialIds }: { papers: SavedPaper[]; initialIds: string | null }) {
  const [picked, setPicked] = useState<number[]>(() =>
    (initialIds ?? "").split(",").map(Number).filter((id) => papers.some((p) => p.id === id)).slice(0, 4),
  );
  const [result, setResult] = useState<{ ids: number[]; data: Comparison } | null>(null);
  const [busy, setBusy] = useState(() => picked.length >= 2); // arriving from the Papers tab starts the comparison
  const [error, setError] = useState<string | null>(null);

  // State is only set in the promise callbacks, after the server answers.
  const run = useCallback(
    (ids: number[]) =>
      api
        .compare(ids.map((id) => papers.find((p) => p.id === id)!.paper))
        .then((data) => (setResult({ ids, data }), setError(null)))
        .catch((err) => setError(err instanceof ApiError ? err.message : "The comparison failed. Please try again."))
        .finally(() => setBusy(false)),
    [papers],
  );

  // Papers picked on the Papers tab are compared straight away (once, on arrival).
  const [initialPicked] = useState(picked);
  useEffect(() => {
    if (initialPicked.length >= 2) void run(initialPicked);
  }, [initialPicked, run]);

  if (papers.length < 2) return papers.length === 0 ? <NoPapers /> : <p className="p-4 text-[13.5px] text-muted-foreground">Save at least two papers to this project to compare them.</p>;

  function compare() {
    setBusy(true);
    void run(picked);
  }

  const toggle = (id: number) =>
    setPicked((list) => (list.includes(id) ? list.filter((x) => x !== id) : list.length < 4 ? [...list, id] : list));

  // Columns, in the order picked; paper ids map back to the project's P numbers.
  const entries = result?.ids.map((id) => papers.find((p) => p.id === id)!) ?? [];
  const numberOfPaper = (paperId: string) => {
    const entry = entries.find((e) => e.paper.id === paperId);
    return entry ? paperNumber(papers, entry.id) : "P??";
  };

  return (
    <div className="h-full overflow-y-auto bg-card">
      <div className="flex flex-col gap-4 p-4 pb-10">
        <TabIntro>
          Pick 2–4 papers. The table is built by code from each abstract, and every value links to the sentence it came from.
          The analysis underneath is written by AI and checked against those quotes; statements that fail the check are left out.
        </TabIntro>

        <fieldset className="rounded-lg border">
          <legend className="sr-only">Papers to compare</legend>
          <ul className="max-h-60 overflow-y-auto">
            {papers.map((entry) => (
              <li key={entry.id} className="border-b last:border-b-0">
                <label className="flex cursor-pointer items-center gap-3 px-4 py-2 hover:bg-accent">
                  <input
                    type="checkbox"
                    checked={picked.includes(entry.id)}
                    disabled={!picked.includes(entry.id) && picked.length >= 4}
                    onChange={() => toggle(entry.id)}
                    className="size-4 shrink-0 accent-primary"
                  />
                  <span className="tabular w-8 shrink-0 text-[12px] text-faint">{paperNumber(papers, entry.id)}</span>
                  <span className="min-w-0 flex-1 truncate text-[13.5px]">{entry.paper.title}</span>
                </label>
              </li>
            ))}
          </ul>
          <div className="flex items-center justify-between gap-2 border-t px-4 py-2">
            <span className="tabular text-[12px] text-muted-foreground">{picked.length} of 4 picked</span>
            <Button size="sm" disabled={picked.length < 2 || busy} onClick={compare}>
              <GitCompareArrows aria-hidden /> {busy ? "Comparing…" : `Compare ${picked.length >= 2 ? picked.length : ""} papers`}
            </Button>
          </div>
        </fieldset>

        {error && <TabError message={error} onRetry={compare} />}
        {busy && (
          <div role="status" className="flex flex-col gap-2">
            <p className="text-[12.5px] text-faint">Building the table and checking the analysis against the abstracts… this can take half a minute.</p>
            <Skeleton className="h-40 w-full" />
          </div>
        )}

        {result && !busy && (
          <>
            <div className="overflow-x-auto rounded-lg border">
              <table className="w-full min-w-[640px] border-collapse text-left">
                <caption className="sr-only">Side-by-side comparison of {entries.length} papers</caption>
                <thead>
                  <tr className="border-b">
                    <th scope="col" className="w-36 px-3 py-2 text-[12px] font-medium text-faint">Compared on</th>
                    {entries.map((entry) => (
                      <th key={entry.id} scope="col" className="px-3 py-2 align-top">
                        <span className="tabular text-[12px] font-medium text-faint">{paperNumber(papers, entry.id)}</span>
                        <span className="mt-0.5 line-clamp-2 text-[12.5px] font-medium leading-[1.4]">{entry.paper.title}</span>
                      </th>
                    ))}
                  </tr>
                </thead>
                {GROUPS.map((group) => {
                  const rows = result.data.table.filter((r) => r.group === group.key);
                  if (rows.length === 0) return null;
                  return (
                    <tbody key={group.key}>
                      {/* A section holding one row of the same name ("Limitations") needs no header: it would repeat the label. */}
                      {!(rows.length === 1 && rows[0].dimension === group.key) && (
                        <tr>
                          <th colSpan={entries.length + 1} scope="colgroup" className="bg-accent/60 px-3 py-1.5 text-[12px] font-semibold">{group.label}</th>
                        </tr>
                      )}
                      {rows.map((row) => (
                        <tr key={row.dimension} className="border-t">
                          <th scope="row" className="px-3 py-2.5 align-top text-[12.5px] font-medium">
                            {ROW_LABEL[row.dimension] ?? row.dimension.charAt(0).toUpperCase() + row.dimension.slice(1)}
                            {row.differs && <span className="mt-0.5 block text-[11.5px] font-normal text-faint">Differs</span>}
                          </th>
                          {result.data.papers.map((paperId) => (
                            <td key={paperId} className="px-3 py-2.5 align-top"><CellView cell={row.cells[paperId]} /></td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  );
                })}
              </table>
            </div>

            <section aria-labelledby="stated-gaps" className="rounded-lg border">
              <h2 id="stated-gaps" className="border-b px-4 py-2 text-[13px] font-semibold">What the authors say is missing</h2>
              {result.data.stated_gaps.length === 0 ? (
                <p className="px-4 py-4 text-[13px] text-muted-foreground">None of these abstracts states a limitation or a need for further research. That does not mean there are none: the full papers may discuss them.</p>
              ) : (
                <ul className="flex flex-col gap-3 p-4">
                  {result.data.stated_gaps.map((gap, i) => (
                    <li key={i}>
                      <p className="mb-1 text-[12px] text-faint"><span className="tabular font-medium text-foreground">{numberOfPaper(gap.paper_id)}</span> · {GAP_LABEL[gap.kind]}</p>
                      <Quote span={gap.quote} />
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <Findings
              synthesis={result.data.analysis}
              pending={false}
              aiConfigured={result.data.analysis !== null}
              number={numberOfPaper}
              minScore={0}
              onRetry={compare}
            />
          </>
        )}
      </div>
    </div>
  );
}
