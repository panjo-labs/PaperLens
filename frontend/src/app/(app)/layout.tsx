"use client";

import { Menu } from "lucide-react";
import { useRouter } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { CommandPalette } from "@/components/shell/command-palette";
import { Sidebar } from "@/components/shell/sidebar";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Logo } from "@/components/brand/logo";

/** The app shell: a quiet sidebar on wide screens, a slide-in one on phones, and the Ctrl+K command menu everywhere. */
export default function AppLayout({ children }: LayoutProps<"/">) {
  const router = useRouter();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [navOpen, setNavOpen] = useState(false);

  useEffect(() => {
    let pendingG = false;
    const onKey = (event: KeyboardEvent) => {
      const typing = event.target instanceof HTMLElement && (event.target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName));
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
        return;
      }
      if (typing || event.ctrlKey || event.metaKey || event.altKey) return;
      if (pendingG && event.key.toLowerCase() === "d") router.push("/dashboard"); // "G then D", as in the sidebar
      pendingG = event.key.toLowerCase() === "g";
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [router]);

  return (
    <div className="flex h-dvh overflow-hidden bg-background">
      <aside className="hidden w-[220px] shrink-0 border-r bg-sidebar md:block">
        {/* Suspense: the sidebar reads the URL, which dynamic routes only know at request time. */}
        <Suspense>
          <Sidebar onOpenPalette={() => setPaletteOpen(true)} />
        </Suspense>
      </aside>

      <Sheet open={navOpen} onOpenChange={setNavOpen}>
        <SheetContent side="left" className="w-[260px] bg-sidebar p-0">
          <SheetTitle className="sr-only">Navigation</SheetTitle>
          <Suspense>
            <Sidebar onOpenPalette={() => { setNavOpen(false); setPaletteOpen(true); }} onNavigate={() => setNavOpen(false)} />
          </Suspense>
        </SheetContent>
      </Sheet>

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-11 shrink-0 items-center gap-2 border-b px-2 md:hidden">
          <button
            type="button"
            aria-label="Open navigation"
            onClick={() => setNavOpen(true)}
            className="flex size-9 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
          >
            <Menu className="size-5" aria-hidden />
          </button>
          <Logo />
        </div>
        <div className="min-h-0 flex-1">{children}</div>
      </div>

      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
    </div>
  );
}
