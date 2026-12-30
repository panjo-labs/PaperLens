import { useId } from "react";

import { cn } from "@/lib/utils";

// The PaperLens mark ("Page meets lens"): the p's stem is a page, its bowl a lens. Where they overlap a lens-shaped
// gap opens, with one finding in focus. Colours follow the theme: the page is the text colour, the lens the evidence
// teal. Geometry matches brand/final/build.py.
const PAGE = "M64 56h44a12 12 0 0 1 12 12v144a12 12 0 0 1-12 12h-44a12 12 0 0 1-12-12v-144a12 12 0 0 1 12-12z";
const LENS = "M92 108a68 68 0 1 1 136 0a68 68 0 1 1-136 0z";
const DOT = { normal: "M152 108a16 16 0 1 1 32 0a16 16 0 1 1-32 0z", small: "M146 108a22 22 0 1 1 44 0a22 22 0 1 1-44 0z" };
const OUTSIDE = "M-50-50h400v400h-400z";

export function LogoMark({ className, small = false }: { className?: string; small?: boolean }) {
  const id = useId();
  return (
    <svg viewBox="0 0 256 256" aria-hidden className={cn("size-5 shrink-0", className)}>
      <defs>
        <clipPath id={`${id}p`}><path clipRule="evenodd" d={OUTSIDE + PAGE} /></clipPath>
        <clipPath id={`${id}l`}><path clipRule="evenodd" d={OUTSIDE + LENS} /></clipPath>
      </defs>
      <g transform="translate(-12 -4)">
        <path className="fill-foreground" clipPath={`url(#${id}l)`} d={PAGE} />
        <path className="fill-certainty" fillRule="evenodd" clipPath={`url(#${id}p)`} d={LENS + (small ? DOT.small : DOT.normal)} />
      </g>
    </svg>
  );
}

/** Mark + name. The name is live text so it stays sharp and selectable; the logo files use outlines. */
export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("flex items-center gap-2 text-[14px] font-semibold tracking-[-0.01em]", className)}>
      <LogoMark small />
      PaperLens
    </span>
  );
}
