"use client";

import { Check, CircleDashed, CircleDot, ExternalLink, GitCompareArrows, Trash2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { NoPapers, paperNumber } from "@/components/project/shared";
import { announceProjectsChanged } from "@/components/shell/use-projects";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { useWide } from "@/hooks/use-wide";
import { ApiError, api } from "@/lib/api";
import type { PaperStatus, SavedPaper } from "@/lib/types";
import { cn } from "@/lib/utils";

const STATUS: { key: PaperStatus; label: string; Icon: typeof Check }[] = [
  { key: "to_read", label: "To read", Icon: CircleDashed },
  { key: "reading", label: "Reading", Icon: CircleDot },
  { key: "done", label: "Done", Icon: Check },
];
const statusOf = (key: PaperStatus) => STATUS.find((s) => s.key === key)!;

interface Props {
  projectId: number;
  papers: SavedPaper[];
  onChange: () => void; // reload the project after an edit
  onCompare: (entryIds: number[]) => void;
}

export function PapersTab({ projectId, papers, onChange, onCompare }: Props) {
  const wide = useWide();
  const [filter, setFilter] = useState<PaperStatus | "all">("all");
  const [selectedId, setSelectedId] = useState<number | null>(papers[0]?.id ?? null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [picked, setPicked] = useState<number[]>([]); // papers ticked for comparing

  if (papers.length === 0) return <NoPapers />;

  const shown = filter === "all" ? papers : papers.filter((p) => p.status === filter);
  const selected = papers.find((p) => p.id === selectedId) ?? null;

  function open(id: number) {
    setSelectedId(id);
    if (!wide) setSheetOpen(true);
  }

  function togglePick(id: number) {
    setPicked((list) => (list.includes(id) ? list.filter((x) => x !== id) : list.length < 4 ? [...list, id] : list));
  }

  const detail = selected && <PaperPanel key={selected.id} projectId={projectId} entry={selected} number={paperNumber(papers, selected.id)} onChange={onChange} />;

  return (
    <div className="flex h-full">
      <section className="@container flex min-w-0 flex-1 flex-col bg-card">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2">
          <div role="radiogroup" aria-label="Show papers" className="flex rounded-md border border-input p-0.5">
            {[{ key: "all" as const, label: "All" }, ...STATUS].map((s) => {
              const count = s.key === "all" ? papers.length : papers.filter((p) => p.status === s.key).length;
              return (
                <button
                  key={s.key}
                  type="button"
                  role="radio"
                  aria-checked={filter === s.key}
                  onClick={() => setFilter(s.key)}
                  className={cn("tabular flex h-6 items-center gap-1.5 rounded-[5px] px-2 text-[12px] text-muted-foreground hover:text-foreground", filter === s.key && "bg-accent text-foreground")}
                >
                  {s.label} <span className="text-faint">{count}</span>
                </button>
              );
            })}
          </div>
          {picked.length > 0 ? (
            <div className="flex items-center gap-2">
              <span className="tabular text-[12px] text-muted-foreground">{picked.length} of 4 picked</span>
              <Button size="sm" variant="ghost" onClick={() => setPicked([])}>Clear</Button>
              <Button size="sm" disabled={picked.length < 2} onClick={() => onCompare(picked)}>
                <GitCompareArrows aria-hidden /> Compare
              </Button>
            </div>
          ) : (
            <p className="text-[12px] text-faint">Tick 2–4 papers to compare them</p>
          )}
        </div>

        <ol aria-label="Papers in this project" className="min-h-0 flex-1 overflow-y-auto">
          {shown.map((entry) => {
            const { Icon, label } = statusOf(entry.status);
            const number = paperNumber(papers, entry.id);
            return (
              <li key={entry.id} className={cn("flex items-center gap-3 border-b px-4 hover:bg-accent", entry.id === selectedId && "bg-accent")}>
                <input
                  type="checkbox"
                  checked={picked.includes(entry.id)}
                  onChange={() => togglePick(entry.id)}
                  disabled={!picked.includes(entry.id) && picked.length >= 4}
                  aria-label={`Pick ${number} to compare`}
                  className="size-4 shrink-0 accent-primary"
                />
                <button
                  type="button"
                  onClick={() => open(entry.id)}
                  aria-current={entry.id === selectedId ? "true" : undefined}
                  className="grid min-w-0 flex-1 grid-cols-[34px_minmax(0,1fr)_auto] items-center gap-x-3 py-2.5 text-left @2xl:grid-cols-[34px_minmax(0,1fr)_minmax(0,180px)_44px_92px]"
                >
                  <span className="tabular text-[12px] text-faint">{number}</span>
                  <span className={cn("line-clamp-2 text-[13.5px] @2xl:line-clamp-1", entry.id === selectedId && "font-medium")}>{entry.paper.title}</span>
                  <span className="hidden min-w-0 gap-1 @2xl:flex">
                    {entry.tags.slice(0, 2).map((tag) => (
                      <span key={tag} className="truncate rounded-sm border px-1.5 text-[11.5px] text-muted-foreground">{tag}</span>
                    ))}
                  </span>
                  <span className="tabular hidden text-[12px] text-muted-foreground @2xl:block">{entry.paper.publication_date?.slice(0, 4) ?? "—"}</span>
                  <span className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
                    <Icon className={cn("size-3.5", entry.status === "done" && "text-foreground")} aria-hidden /> {label}
                  </span>
                </button>
              </li>
            );
          })}
          {shown.length === 0 && <li className="px-4 py-5 text-[13px] text-muted-foreground">No papers with this status.</li>}
        </ol>
      </section>

      {wide ? (
        <aside aria-label="Selected paper" className="w-[380px] shrink-0 overflow-y-auto border-l bg-card">{detail}</aside>
      ) : (
        <Sheet open={sheetOpen && selected !== null} onOpenChange={setSheetOpen}>
          <SheetContent side="right" className="w-full overflow-y-auto bg-card p-0 sm:max-w-md">
            <SheetTitle className="sr-only">Selected paper</SheetTitle>
            {detail}
          </SheetContent>
        </Sheet>
      )}
    </div>
  );
}

/** Status, tags, notes and the abstract of one saved paper. Every edit is saved to the server straight away. */
function PaperPanel({ projectId, entry, number, onChange }: { projectId: number; entry: SavedPaper; number: string; onChange: () => void }) {
  const [notes, setNotes] = useState(entry.notes);
  const [savedNotes, setSavedNotes] = useState(entry.notes);
  const [tagDraft, setTagDraft] = useState("");
  const [confirmRemove, setConfirmRemove] = useState(false);
  const paper = entry.paper;
  const link = paper.doi ? `https://doi.org/${paper.doi}` : paper.url;

  async function save(change: Parameters<typeof api.updatePaper>[2], done?: string) {
    try {
      await api.updatePaper(projectId, entry.id, change);
      if (done) toast.success(done);
      onChange();
      announceProjectsChanged();
      return true;
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "The change could not be saved.");
      return false;
    }
  }

  async function saveNotes() {
    if (notes === savedNotes) return;
    if (await save({ notes })) setSavedNotes(notes);
  }

  // Save unsaved notes if the panel closes or another paper is opened (only then, not on every keystroke).
  const pending = useRef({ notes, savedNotes });
  useEffect(() => {
    pending.current = { notes, savedNotes };
  });
  useEffect(
    () => () => {
      const { notes: text, savedNotes: saved } = pending.current;
      if (text !== saved) api.updatePaper(projectId, entry.id, { notes: text }).catch(() => {});
    },
    [projectId, entry.id],
  );

  function addTag(e: React.FormEvent) {
    e.preventDefault();
    const tag = tagDraft.trim().toLowerCase();
    if (!tag || entry.tags.includes(tag)) return setTagDraft("");
    setTagDraft("");
    void save({ tags: [...entry.tags, tag] });
  }

  async function remove() {
    try {
      await api.removePaper(projectId, entry.id);
      toast.success("Removed from the project");
      announceProjectsChanged();
      onChange();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "The paper could not be removed.");
    }
  }

  return (
    <div className="flex flex-col gap-5 p-5">
      <div>
        <p className="tabular text-[12px] text-faint">{number} · {paper.source === "pubmed" ? "PubMed" : paper.source === "crossref" ? "Crossref" : paper.source}</p>
        <h2 className="mt-1 text-[16px] font-semibold leading-[1.35]">{paper.title}</h2>
        <p className="mt-1.5 text-[12.5px] text-muted-foreground">
          {paper.authors.slice(0, 3).join(", ")}{paper.authors.length > 3 && " et al."}
        </p>
        <p className="text-[12.5px] text-muted-foreground">{[paper.journal, paper.publication_date?.slice(0, 4)].filter(Boolean).join(" · ")}</p>
        {link && (
          <Button asChild size="sm" variant="outline" className="mt-3">
            <a href={link} target="_blank" rel="noreferrer">Open source <ExternalLink aria-hidden /></a>
          </Button>
        )}
      </div>

      <fieldset>
        <legend className="mb-1.5 text-[12px] font-medium text-faint">Reading status</legend>
        <div role="radiogroup" aria-label="Reading status" className="flex rounded-md border border-input p-0.5">
          {STATUS.map(({ key, label, Icon }) => (
            <button
              key={key}
              type="button"
              role="radio"
              aria-checked={entry.status === key}
              onClick={() => entry.status !== key && void save({ status: key }, `Marked as ${label.toLowerCase()}`)}
              className={cn("flex h-7 flex-1 items-center justify-center gap-1.5 rounded-[5px] text-[12.5px] text-muted-foreground hover:text-foreground", entry.status === key && "bg-accent font-medium text-foreground")}
            >
              <Icon className="size-3.5" aria-hidden /> {label}
            </button>
          ))}
        </div>
      </fieldset>

      <div>
        <h3 className="mb-1.5 text-[12px] font-medium text-faint">Tags</h3>
        <ul className="flex flex-wrap gap-1.5">
          {entry.tags.map((tag) => (
            <li key={tag} className="flex items-center gap-1 rounded-sm border py-0.5 pl-2 pr-1 text-[12px]">
              {tag}
              <button type="button" aria-label={`Remove tag ${tag}`} onClick={() => void save({ tags: entry.tags.filter((t) => t !== tag) })} className="rounded-sm p-0.5 text-faint hover:text-foreground">
                <X className="size-3" aria-hidden />
              </button>
            </li>
          ))}
          <li>
            <form onSubmit={addTag}>
              <label htmlFor="new-tag" className="sr-only">Add a tag</label>
              <input id="new-tag" value={tagDraft} onChange={(e) => setTagDraft(e.target.value)} placeholder="Add tag…" maxLength={40} className="h-6 w-24 rounded-sm border border-dashed border-input bg-transparent px-1.5 text-[12px] outline-none placeholder:text-faint focus-visible:border-ring" />
            </form>
          </li>
        </ul>
      </div>

      <div>
        <div className="mb-1.5 flex items-center justify-between">
          <label htmlFor="paper-notes" className="text-[12px] font-medium text-faint">Notes</label>
          <span className="text-[11.5px] text-faint" aria-live="polite">{notes === savedNotes ? (savedNotes ? "Saved" : "") : "Unsaved"}</span>
        </div>
        <textarea
          id="paper-notes"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          onBlur={() => void saveNotes()}
          rows={5}
          maxLength={20000}
          placeholder="What matters in this paper for your question?"
          className="field-sizing-content min-h-24 w-full resize-none rounded-md border border-input bg-background px-2.5 py-2 text-[13px] leading-[1.5] outline-none placeholder:text-faint focus-visible:border-ring"
        />
        <p className="mt-1 text-[11.5px] text-faint">Saved when you click outside the box.</p>
      </div>

      <div className="border-t pt-4">
        <h3 className="text-[12px] font-medium text-faint">Abstract</h3>
        {paper.abstract ? (
          <p className="mt-1.5 whitespace-pre-line text-[13px] leading-[1.6] text-muted-foreground">{paper.abstract}</p>
        ) : (
          <p className="mt-1.5 text-[13px] text-muted-foreground">This paper has no abstract in PubMed or Crossref.</p>
        )}
      </div>

      <div className="border-t pt-4">
        <Button size="sm" variant="ghost" className="text-destructive hover:text-destructive" onClick={() => setConfirmRemove(true)}>
          <Trash2 aria-hidden /> Remove from project
        </Button>
      </div>

      <Dialog open={confirmRemove} onOpenChange={setConfirmRemove}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Remove this paper?</DialogTitle>
            <DialogDescription>Its notes and tags will be deleted too. You can save the paper again from a search, but the notes cannot be recovered.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose asChild><Button variant="outline">Cancel</Button></DialogClose>
            <Button variant="destructive" onClick={() => { setConfirmRemove(false); void remove(); }}>Remove</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
