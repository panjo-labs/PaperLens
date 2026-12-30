"use client";

import {
  FolderOpen,
  LayoutDashboard,
  LogIn,
  LogOut,
  Monitor,
  Moon,
  Search,
  Sun,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useTheme } from "next-themes";

import { useAuth } from "@/components/auth-provider";
import { useProjects } from "@/components/shell/use-projects";
import {
  Command,
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  CommandShortcut,
} from "@/components/ui/command";

export function CommandPalette({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const router = useRouter();
  const { setTheme } = useTheme();
  const { user, signOut } = useAuth();
  const { projects } = useProjects();

  const run = (action: () => void) => {
    onOpenChange(false);
    action();
  };

  return (
    <CommandDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Command menu"
      description="Jump to a page or run a command"
    >
      {/* The dialog no longer adds the cmdk root itself, so wrap the contents in Command. */}
      <Command>
        <CommandInput placeholder="Type a command or a project name…" />
        <CommandList>
          <CommandEmpty>Nothing matches.</CommandEmpty>
          <CommandGroup heading="Go to">
            <CommandItem onSelect={() => run(() => router.push("/?focus=1"))}>
              <Search /> New search <CommandShortcut>/</CommandShortcut>
            </CommandItem>
            <CommandItem onSelect={() => run(() => router.push("/dashboard"))}>
              <LayoutDashboard /> Dashboard{" "}
              <CommandShortcut>G D</CommandShortcut>
            </CommandItem>
          </CommandGroup>
          {projects.length > 0 && (
            <CommandGroup heading="Projects">
              {projects.map((project) => (
                <CommandItem
                  key={project.id}
                  value={`project ${project.name}`}
                  onSelect={() =>
                    run(() => router.push(`/projects/${project.id}`))
                  }
                >
                  <FolderOpen /> {project.name}
                </CommandItem>
              ))}
            </CommandGroup>
          )}
          <CommandSeparator />
          <CommandGroup heading="Theme">
            <CommandItem onSelect={() => run(() => setTheme("light"))}>
              <Sun /> Light theme
            </CommandItem>
            <CommandItem onSelect={() => run(() => setTheme("dark"))}>
              <Moon /> Dark theme
            </CommandItem>
            <CommandItem onSelect={() => run(() => setTheme("system"))}>
              <Monitor /> Same as system
            </CommandItem>
          </CommandGroup>
          <CommandGroup heading="Account">
            {user ? (
              <CommandItem onSelect={() => run(() => void signOut())}>
                <LogOut /> Sign out
              </CommandItem>
            ) : (
              <CommandItem onSelect={() => run(() => router.push("/sign-in"))}>
                <LogIn /> Sign in
              </CommandItem>
            )}
          </CommandGroup>
        </CommandList>
      </Command>
    </CommandDialog>
  );
}
