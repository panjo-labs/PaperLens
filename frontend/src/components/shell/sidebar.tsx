"use client";

import { LayoutDashboard, LogIn, LogOut, Monitor, Moon, Search, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";

import { useAuth } from "@/components/auth-provider";
import { useProjects } from "@/components/shell/use-projects";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";
import { Logo } from "@/components/brand/logo";

const NAV = [
  { href: "/", label: "Search", icon: Search, keys: "/" },
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard, keys: "G D" },
];

export function Sidebar({ onOpenPalette, onNavigate }: { onOpenPalette: () => void; onNavigate?: () => void }) {
  const pathname = usePathname();
  const { user, signOut } = useAuth();
  const { projects } = useProjects();
  const { theme, setTheme } = useTheme();

  return (
    <nav aria-label="Main" className="flex h-full flex-col gap-1 px-2.5 py-3">
      <Logo className="px-2.5 pb-3 pt-1" />

      <button
        type="button"
        onClick={onOpenPalette}
        className="mx-0.5 mb-3 flex h-8 items-center justify-between rounded-md border border-input bg-card px-2.5 text-[12.5px] text-faint transition-colors hover:border-faint hover:text-muted-foreground"
      >
        <span>Search or jump to…</span>
        <kbd className="font-sans text-[11px] text-faint">Ctrl K</kbd>
      </button>

      {NAV.map(({ href, label, icon: Icon, keys }) => {
        const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            onClick={onNavigate}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[13px] text-muted-foreground transition-colors hover:bg-sidebar-accent hover:text-foreground",
              active && "bg-sidebar-accent font-medium text-foreground",
            )}
          >
            <Icon className="size-4 shrink-0" aria-hidden />
            <span className="flex-1">{label}</span>
            <span className="text-[11px] text-faint">{keys}</span>
          </Link>
        );
      })}

      <h2 className="mt-5 px-2.5 pb-1 text-[11.5px] font-medium text-faint">Projects</h2>
      {user ? (
        projects.length ? (
          <ul className="flex flex-col gap-0.5">
            {projects.map((project) => {
              const count = project.paper_counts.to_read + project.paper_counts.reading + project.paper_counts.done;
              return (
                <li key={project.id}>
                  <Link
                    href={`/projects/${project.id}`}
                    onClick={onNavigate}
                    className="flex h-8 items-center gap-2 rounded-md px-2.5 text-[13px] text-muted-foreground transition-colors hover:bg-sidebar-accent hover:text-foreground"
                  >
                    <span className="flex-1 truncate">{project.name}</span>
                    <span className="tabular text-[11.5px] text-faint" aria-label={`${count} papers`}>
                      {count}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="px-2.5 text-[12.5px] leading-snug text-faint">Save a paper from a search to start a project.</p>
        )
      ) : (
        <p className="px-2.5 text-[12.5px] leading-snug text-faint">Sign in to keep papers in projects.</p>
      )}

      <div className="mt-auto flex items-center gap-1 pt-3">
        {user ? (
          <DropdownMenu>
            <DropdownMenuTrigger className="flex h-8 min-w-0 flex-1 items-center gap-2 rounded-md px-2.5 text-left text-[13px] text-muted-foreground hover:bg-sidebar-accent hover:text-foreground">
              <span className="truncate">{user.email}</span>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-56">
              <DropdownMenuLabel className="truncate text-[12px] font-normal text-muted-foreground">{user.email}</DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => void signOut()}>
                <LogOut className="size-4" aria-hidden /> Sign out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        ) : (
          <Link
            href="/sign-in"
            onClick={onNavigate}
            className="flex h-8 flex-1 items-center gap-2 rounded-md px-2.5 text-[13px] text-muted-foreground hover:bg-sidebar-accent hover:text-foreground"
          >
            <LogIn className="size-4" aria-hidden /> Sign in
          </Link>
        )}
        <DropdownMenu>
          <DropdownMenuTrigger
            aria-label="Theme"
            className="flex size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-sidebar-accent hover:text-foreground"
          >
            {theme === "dark" ? <Moon className="size-4" /> : theme === "light" ? <Sun className="size-4" /> : <Monitor className="size-4" />}
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuLabel className="text-[12px] font-normal text-muted-foreground">Theme</DropdownMenuLabel>
            <DropdownMenuRadioGroup value={theme ?? "system"} onValueChange={setTheme}>
              <DropdownMenuRadioItem value="light">Light</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="dark">Dark</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="system">Same as system</DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </nav>
  );
}
