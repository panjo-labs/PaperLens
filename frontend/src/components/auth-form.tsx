"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useId, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError } from "@/lib/api";
import { Logo } from "@/components/brand/logo";

export function AuthForm({ mode }: { mode: "sign-in" | "sign-up" }) {
  const { signIn, signUp } = useAuth();
  const router = useRouter();
  const next = useSearchParams().get("next") ?? "/";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const errorId = useId();
  const hintId = useId();
  const signingUp = mode === "sign-up";

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await (signingUp ? signUp : signIn)(email, password);
      router.replace(next.startsWith("/") ? next : "/"); // only ever return to a page of this app
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-dvh items-center justify-center bg-background px-4">
      <div className="w-full max-w-[360px]">
        <Logo className="mb-8" />
        <h1 className="text-[22px] font-semibold tracking-[-0.015em]">{signingUp ? "Create your account" : "Sign in"}</h1>
        <p className="mt-1.5 text-[13.5px] text-muted-foreground">
          {signingUp ? "Projects, notes and citations are kept in your account." : "Pick up your projects where you left them."}
        </p>

        <form onSubmit={submit} className="mt-7 flex flex-col gap-4" noValidate>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="email">Email</Label>
            <Input
              id="email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              aria-describedby={error ? errorId : undefined}
              aria-invalid={Boolean(error)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="password">Password</Label>
            <Input
              id="password"
              type="password"
              autoComplete={signingUp ? "new-password" : "current-password"}
              required
              minLength={signingUp ? 8 : undefined}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              aria-describedby={[signingUp ? hintId : "", error ? errorId : ""].join(" ").trim() || undefined}
              aria-invalid={Boolean(error)}
            />
            {signingUp && (
              <p id={hintId} className="text-[12.5px] text-faint">
                At least 8 characters.
              </p>
            )}
          </div>
          {error && (
            <p id={errorId} role="alert" className="text-[13px] text-destructive">
              {error}
            </p>
          )}
          <Button type="submit" disabled={busy || !email || !password} className="mt-1 h-9">
            {busy ? (signingUp ? "Creating account…" : "Signing in…") : signingUp ? "Create account" : "Sign in"}
          </Button>
        </form>

        <p className="mt-6 text-[13px] text-muted-foreground">
          {signingUp ? "Already have an account? " : "New to PaperLens? "}
          <Link href={signingUp ? "/sign-in" : "/sign-up"} className="text-primary underline">
            {signingUp ? "Sign in" : "Create an account"}
          </Link>
        </p>
        <p className="mt-2 text-[13px] text-muted-foreground">
          <Link href="/" className="underline">
            Search without an account
          </Link>
        </p>
      </div>
    </main>
  );
}
