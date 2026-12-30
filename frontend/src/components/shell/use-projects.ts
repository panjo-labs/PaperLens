"use client";

import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { api } from "@/lib/api";
import type { Project } from "@/lib/types";

const CHANGED = "paperlens:projects-changed";

/** Tell every project list on the page to reload (after a project is created or a paper is saved). */
export function announceProjectsChanged() {
  window.dispatchEvent(new Event(CHANGED));
}

/** The signed-in user's active projects; empty when signed out. */
export function useProjects() {
  const { user } = useAuth();
  const [projects, setProjects] = useState<Project[]>([]);

  useEffect(() => {
    if (!user) return;
    let alive = true; // ignore answers that arrive after sign-out or unmount
    const load = () =>
      api
        .projects()
        .then((list) => alive && setProjects(list))
        .catch(() => alive && setProjects([]));
    load();
    window.addEventListener(CHANGED, load);
    return () => {
      alive = false;
      window.removeEventListener(CHANGED, load);
    };
  }, [user]);

  return { projects: user ? projects : [] };
}
