"use client";

import { Check, ChevronDown, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { useAuth } from "@/components/auth-provider";
import { announceProjectsChanged, useProjects } from "@/components/shell/use-projects";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, api } from "@/lib/api";
import type { Paper } from "@/lib/types";

/** The one action colour on the search screen: save the selected paper into a project (or start one). */
export function SaveToProject({ paper }: { paper: Paper }) {
  const { user } = useAuth();
  const { projects } = useProjects();
  const [saved, setSaved] = useState<Set<number>>(new Set());
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  if (!user) {
    return (
      <Button asChild className="h-8">
        <Link href="/sign-in?next=/">Sign in to save</Link>
      </Button>
    );
  }

  async function save(projectId: number, projectName: string) {
    try {
      await api.savePaper(projectId, paper);
      setSaved((s) => new Set(s).add(projectId));
      announceProjectsChanged();
      toast.success(`Saved to ${projectName}`);
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Could not save the paper.");
    }
  }

  async function createAndSave(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const project = await api.createProject(name.trim());
      await save(project.id, project.name);
      setCreating(false);
      setName("");
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Could not create the project.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button className="h-8">
            Save to project <ChevronDown aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-60">
          {projects.length > 0 && <DropdownMenuLabel className="text-[12px] font-normal text-muted-foreground">Your projects</DropdownMenuLabel>}
          {projects.map((project) => (
            <DropdownMenuItem key={project.id} onSelect={() => void save(project.id, project.name)} disabled={saved.has(project.id)}>
              <span className="flex-1 truncate">{project.name}</span>
              {saved.has(project.id) && <Check className="size-4 text-certainty" aria-label="saved" />}
            </DropdownMenuItem>
          ))}
          {projects.length > 0 && <DropdownMenuSeparator />}
          <DropdownMenuItem onSelect={() => setCreating(true)}>
            <Plus aria-hidden /> New project…
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent className="sm:max-w-[400px]">
          <form onSubmit={createAndSave}>
            <DialogHeader>
              <DialogTitle>New project</DialogTitle>
              <DialogDescription>The paper is saved into it straight away.</DialogDescription>
            </DialogHeader>
            <div className="my-4 flex flex-col gap-1.5">
              <Label htmlFor="project-name">Project name</Label>
              <Input id="project-name" autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={200} placeholder="e.g. Thesis chapter 2" />
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setCreating(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={busy || !name.trim()}>
                {busy ? "Creating…" : "Create and save"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}
