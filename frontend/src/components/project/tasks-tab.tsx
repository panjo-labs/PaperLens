"use client";

import { Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { TabError } from "@/components/project/shared";
import { announceProjectsChanged } from "@/components/shell/use-projects";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, api } from "@/lib/api";
import type { Task } from "@/lib/types";
import { cn } from "@/lib/utils";

const today = () => new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD, local time
const dateText = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

export function TasksTab({ projectId, onChange }: { projectId: number; onChange: () => void }) {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");

  const load = useCallback(() => {
    api
      .projectTasks(projectId)
      .then((list) => (setTasks(list), setError(null)))
      .catch((err) => setError(err instanceof ApiError ? err.message : "The tasks could not be loaded."));
  }, [projectId]);

  useEffect(load, [load]);

  async function run(action: () => Promise<unknown>, failure: string) {
    try {
      await action();
      load();
      onChange();
      announceProjectsChanged();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : failure);
    }
  }

  function add(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim()) return;
    void run(() => api.addTask(title.trim(), projectId, due || null), "The task could not be added.");
    setTitle("");
    setDue("");
  }

  const open = tasks?.filter((t) => !t.done) ?? [];
  const done = tasks?.filter((t) => t.done) ?? [];
  const field = "h-8 rounded-md border border-input bg-background px-2 text-[13px] outline-none focus-visible:border-ring";

  // A plain render function (not a component), so rows are not re-created as new component types each render.
  function row(task: Task) {
    const overdue = !task.done && task.due_date !== null && task.due_date < today();
    return (
      <li key={task.id} className="group flex items-start gap-3 border-b px-4 py-2.5 last:border-b-0">
        <input
          id={`ptask-${task.id}`}
          type="checkbox"
          checked={task.done}
          onChange={() => void run(() => api.setTaskDone(task.id, !task.done), "The task could not be updated.")}
          className="mt-0.5 size-4 shrink-0 accent-primary"
        />
        <label htmlFor={`ptask-${task.id}`} className="min-w-0 flex-1 cursor-pointer">
          <span className={cn("block text-[13.5px] leading-[1.45]", task.done && "text-muted-foreground line-through")}>{task.title}</span>
          {task.due_date && (
            <span className={cn("tabular mt-0.5 block text-[12px] text-faint", overdue && "font-medium text-warning")}>
              {overdue ? `Overdue · was due ${dateText(task.due_date)}` : `Due ${dateText(task.due_date)}`}
            </span>
          )}
        </label>
        <Button
          size="icon"
          variant="ghost"
          className="size-7 shrink-0 text-faint opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 focus-visible:opacity-100"
          aria-label={`Delete task: ${task.title}`}
          onClick={() => void run(() => api.deleteTask(task.id), "The task could not be deleted.")}
        >
          <Trash2 aria-hidden />
        </Button>
      </li>
    );
  }

  return (
    <div className="h-full overflow-y-auto bg-card">
      <div className="mx-auto flex max-w-[720px] flex-col gap-4 p-4 pb-10">
        <form onSubmit={add} className="flex flex-wrap gap-2">
          <label htmlFor="ptask-title" className="sr-only">New task</label>
          <input id="ptask-title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Add a task for this project" maxLength={500} className={cn(field, "min-w-0 flex-1 basis-56 placeholder:text-faint")} />
          <label htmlFor="ptask-due" className="sr-only">Due date (optional)</label>
          <input id="ptask-due" type="date" value={due} onChange={(e) => setDue(e.target.value)} className={cn(field, "tabular")} />
          <Button type="submit" size="sm" disabled={!title.trim()}><Plus aria-hidden /> Add</Button>
        </form>

        {error && <TabError message={error} onRetry={load} />}
        {!tasks && !error && <Skeleton className="h-24 w-full" />}
        {tasks && (
          <>
            <section aria-labelledby="open-tasks" className="rounded-lg border">
              <h2 id="open-tasks" className="tabular border-b px-4 py-2 text-[13px] font-semibold">Open · {open.length}</h2>
              {open.length === 0 ? <p className="px-4 py-4 text-[13px] text-muted-foreground">Nothing open. Add a task above.</p> : <ul>{open.map(row)}</ul>}
            </section>
            {done.length > 0 && (
              <section aria-labelledby="done-tasks" className="rounded-lg border">
                <h2 id="done-tasks" className="tabular border-b px-4 py-2 text-[13px] font-semibold">Done · {done.length}</h2>
                <ul>{done.map(row)}</ul>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  );
}
