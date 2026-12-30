"use client";

import { forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY, type SimulationNodeDatum } from "d3-force";
import { Maximize2, Minus, Plus } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import type { NetworkEdge, NetworkNode, NodeType, ProjectNetwork } from "@/lib/types";
import { cn } from "@/lib/utils";

export type Layout = "timeline" | "network";

interface Props {
  network: ProjectNetwork;
  layout: Layout;
  types: Set<NodeType>; // node types shown in the network layout
  query: string; // nodes whose label matches stay bright; the rest dim
  selectedId: string | null;
  onSelect: (id: string) => void;
}

type View = { x: number; y: number; k: number };
type Placed = NetworkNode & SimulationNodeDatum & { r: number; tx?: number };

const ROLE_TEXT = { saved: "In your project", reference: "Cited by your papers", citing: "Cites your papers", related: "Related" } as const;
const TYPE_TEXT = { paper: "Paper", researcher: "Researcher", journal: "Journal", institution: "Institution" } as const;

/** Paper size grows with citations (square root, so a few famous papers do not swamp the rest). */
function radius(node: NetworkNode) {
  if (node.type !== "paper") return 5;
  const size = 5 + Math.min(9, Math.sqrt(node.cited_by_count ?? 0) / 3);
  return node.role === "saved" ? Math.max(size, 8) : size; // your own papers never shrink out of sight
}

function fillClass(node: NetworkNode) {
  if (node.type !== "paper") return "fill-graph-other";
  if (node.role === "saved") return "fill-foreground";
  if (node.role === "reference") return "fill-graph-reference";
  if (node.role === "citing") return "fill-graph-citing";
  return "fill-graph-other";
}

/** Runs the force layout once, to rest, so the picture is stable and nothing moves on screen. */
function computeLayout(network: ProjectNetwork, layout: Layout, types: Set<NodeType>) {
  const shown = network.nodes.filter((n) => (layout === "timeline" ? n.type === "paper" : types.has(n.type)));
  const ids = new Set(shown.map((n) => n.id));
  const nodes: Placed[] = shown.map((n) => ({ ...n, r: radius(n) }));
  const edges = network.edges.filter((e) => ids.has(e.source) && ids.has(e.target) && (layout === "network" || e.type === "cites"));
  const links = edges.map((e) => ({ source: e.source, target: e.target }));

  const years = nodes.map((n) => n.year).filter((y): y is number => y !== null);
  const minYear = Math.min(...years);
  const maxYear = Math.max(...years);
  const span = Math.max(1, maxYear - minYear);
  const width = Math.max(500, Math.sqrt(nodes.length) * 80); // keeps the timeline roughly 2:1, not a thin strip
  const unknownX = width + 80; // papers without a year sit in their own column on the right
  const xOf = (year: number | null) => (year === null ? unknownX : ((year - minYear) / span) * width);

  const sim = forceSimulation(nodes).stop();
  if (layout === "timeline") {
    nodes.forEach((n, i) => {
      n.tx = xOf(n.year);
      n.x = n.tx;
      n.y = ((i % 9) - 4) * 22; // a fixed spread (not random), so the same project always draws the same picture
    });
    sim
      .force("x", forceX<Placed>((n) => n.tx ?? 0).strength(1))
      .force("y", forceY(0).strength(0.02))
      .force("charge", forceManyBody().strength(-18)) // years are fixed, so this spreads papers up and down
      .force("collide", forceCollide<Placed>((n) => n.r + 5));
  } else {
    sim
      .force("link", forceLink(links).id((n) => (n as Placed).id).distance(46).strength(0.5))
      .force("charge", forceManyBody().strength(-70))
      .force("x", forceX(0).strength(0.04))
      .force("y", forceY(0).strength(0.04))
      .force("collide", forceCollide<Placed>((n) => n.r + 3));
  }
  for (let i = 0; i < 320; i++) sim.tick();

  // Year ticks for the timeline: about eight, on round years.
  const step = [1, 2, 5, 10, 20, 50].find((s) => span / s <= 8) ?? 100;
  const ticks = layout === "timeline" && years.length ? Array.from({ length: Math.floor(span / step) + 1 }, (_, i) => Math.ceil(minYear / step) * step + i * step).filter((y) => y <= maxYear) : [];
  return { nodes, edges, ticks, xOf, hasUnknown: layout === "timeline" && nodes.some((n) => n.year === null), unknownX };
}

export function NetworkGraph({ network, layout, types, query, selectedId, onSelect }: Props) {
  const svgRef = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState({ w: 800, h: 520 });
  // The user's pan/zoom, remembered against the fit it started from; a new layout or size resets it to the fit.
  const [userView, setUserView] = useState<{ base: View; v: View } | null>(null);
  const [hover, setHover] = useState<{ node: Placed; x: number; y: number } | null>(null);
  const drag = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  const [panning, setPanning] = useState(false); // hides the tooltip while the graph is dragged

  const graph = useMemo(() => computeLayout(network, layout, types), [network, layout, types]);
  const byId = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph]);

  // Fit the whole graph in view whenever the layout or the panel size changes.
  const fit = useMemo(() => {
    const xs = graph.nodes.map((n) => n.x ?? 0);
    const ys = graph.nodes.map((n) => n.y ?? 0);
    const [x0, x1, y0, y1] = [Math.min(...xs) - 40, Math.max(...xs) + 40, Math.min(...ys) - 60, Math.max(...ys) + 40];
    const k = Math.min(size.w / (x1 - x0 || 1), size.h / (y1 - y0 || 1), 2.5);
    return { k, x: size.w / 2 - ((x0 + x1) / 2) * k, y: size.h / 2 - ((y0 + y1) / 2) * k };
  }, [graph, size]);
  const view = userView && userView.base === fit ? userView.v : fit;
  const setView = (change: (v: View) => View) => setUserView({ base: fit, v: change(view) });
  // The wheel handler is registered once, so it reads the latest view and fit from a ref.
  const latest = useRef({ view, fit });
  useEffect(() => {
    latest.current = { view, fit };
  });

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const observer = new ResizeObserver(([entry]) => setSize({ w: entry.contentRect.width, h: entry.contentRect.height }));
    observer.observe(svg);
    // Wheel zoom around the pointer. Registered by hand because React's wheel listener cannot prevent page scrolling.
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const box = svg.getBoundingClientRect();
      const px = event.clientX - box.left;
      const py = event.clientY - box.top;
      const { view: v, fit: base } = latest.current;
      const k = Math.min(8, Math.max(0.2, v.k * Math.exp(-event.deltaY * 0.0015)));
      setUserView({ base, v: { k, x: px - ((px - v.x) / v.k) * k, y: py - ((py - v.y) / v.k) * k } });
    };
    svg.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      observer.disconnect();
      svg.removeEventListener("wheel", onWheel);
    };
  }, []);

  const zoomBy = (factor: number) =>
    setView((v) => {
      const k = Math.min(8, Math.max(0.2, v.k * factor));
      return { k, x: size.w / 2 - ((size.w / 2 - v.x) / v.k) * k, y: size.h / 2 - ((size.h / 2 - v.y) / v.k) * k };
    });

  const q = query.trim().toLowerCase();
  const matches = (n: NetworkNode) => !q || n.label.toLowerCase().includes(q);
  const neighbours = useMemo(() => {
    const set = new Set<string>();
    if (!selectedId) return set;
    for (const e of graph.edges) {
      if (e.source === selectedId) set.add(e.target);
      if (e.target === selectedId) set.add(e.source);
    }
    return set;
  }, [graph, selectedId]);

  const edgeEnd = (id: NetworkEdge["source"]) => byId.get(id);
  const showLabel = (n: Placed) => n.id === selectedId || (q !== "" && matches(n)) || (view.k > 1.8 && n.type === "paper" && n.role === "saved") || view.k > 3;
  const short = (text: string) => (text.length > 34 ? `${text.slice(0, 32)}…` : text);

  return (
    <div className="relative h-full min-h-[420px] w-full overflow-hidden">
      <svg
        ref={svgRef}
        role="img"
        aria-label={`${layout === "timeline" ? "Citation timeline" : "Research network"} with ${graph.nodes.length} nodes. The Papers and Researchers views list the same items as text.`}
        className="h-full w-full cursor-grab touch-none select-none active:cursor-grabbing"
        onPointerDown={(e) => {
          drag.current = { x: e.clientX, y: e.clientY, moved: false };
          (e.target as Element).setPointerCapture?.(e.pointerId);
        }}
        onPointerMove={(e) => {
          const d = drag.current;
          if (!d) return;
          const dx = e.clientX - d.x;
          const dy = e.clientY - d.y;
          if (!d.moved && Math.abs(dx) + Math.abs(dy) > 3) {
            d.moved = true;
            setPanning(true);
          }
          if (d.moved) {
            setView((v) => ({ ...v, x: v.x + dx, y: v.y + dy }));
            d.x = e.clientX;
            d.y = e.clientY;
          }
        }}
        onPointerUp={() => {
          setPanning(false);
          setTimeout(() => (drag.current = null)); // after the click handler has seen whether this was a drag
        }}
      >
        <g transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
          {graph.ticks.map((year) => (
            <g key={year}>
              <line x1={graph.xOf(year)} x2={graph.xOf(year)} y1={-2000} y2={2000} className="stroke-border" strokeWidth={1 / view.k} />
              <text x={graph.xOf(year) + 4 / view.k} y={(12 - view.y) / view.k} fontSize={11 / view.k} className="tabular fill-faint">{year}</text>
            </g>
          ))}
          {graph.hasUnknown && (
            <text x={graph.unknownX - 30 / view.k} y={(12 - view.y) / view.k} fontSize={11 / view.k} className="fill-faint">Year unknown</text>
          )}

          {graph.edges.map((e, i) => {
            const a = edgeEnd(e.source);
            const b = edgeEnd(e.target);
            if (!a || !b) return null;
            const lit = selectedId !== null && (e.source === selectedId || e.target === selectedId);
            return (
              <line
                key={i}
                x1={a.x} y1={a.y} x2={b.x} y2={b.y}
                className={cn(lit ? "stroke-foreground/70" : "stroke-foreground/[0.07]", q && !(matches(a) && matches(b)) && "opacity-30")}
                strokeWidth={(lit ? 1.5 : 1) / view.k}
              />
            );
          })}

          {graph.nodes.map((n) => {
            const dim = (q && !matches(n)) || (selectedId !== null && n.id !== selectedId && !neighbours.has(n.id) && !q);
            const selected = n.id === selectedId;
            const shape = { className: cn(fillClass(n), "stroke-card"), strokeWidth: 2 / view.k };
            return (
              <g
                key={n.id}
                transform={`translate(${n.x} ${n.y})`}
                className={cn("cursor-pointer transition-opacity", dim && "opacity-25")}
                onPointerEnter={(e) => setHover({ node: n, x: e.nativeEvent.offsetX, y: e.nativeEvent.offsetY })}
                onPointerLeave={() => setHover(null)}
                onClick={() => !drag.current?.moved && onSelect(n.id)}
              >
                {/* An invisible larger circle makes small nodes easy to hit. */}
                <circle r={Math.max(n.r, 9 / view.k)} className="fill-transparent" />
                {n.type === "paper" && <circle r={n.r} {...shape} />}
                {n.type === "researcher" && <rect x={-n.r} y={-n.r} width={n.r * 2} height={n.r * 2} rx={n.r / 2} {...shape} />}
                {n.type === "journal" && <rect x={-n.r} y={-n.r} width={n.r * 2} height={n.r * 2} transform="rotate(45)" {...shape} />}
                {n.type === "institution" && <path d={`M0 ${-n.r * 1.2}L${n.r * 1.1} ${n.r * 0.8}H${-n.r * 1.1}Z`} {...shape} />}
                {(selected || (n.type === "paper" && n.role === "saved")) && (
                  <circle r={n.r + 4 / view.k} className={selected ? "fill-none stroke-primary" : "fill-none stroke-foreground/50"} strokeWidth={(selected ? 2 : 1) / view.k} />
                )}
                {showLabel(n) && (
                  <text x={n.r + 5 / view.k} y={4 / view.k} fontSize={11.5 / view.k} className={cn("pointer-events-none fill-foreground", selected && "font-semibold")} paintOrder="stroke" stroke="var(--card)" strokeWidth={3 / view.k}>
                    {short(n.label)}
                  </text>
                )}
              </g>
            );
          })}
        </g>
      </svg>

      {hover && !panning && (
        <div className="pointer-events-none absolute z-10 max-w-72 rounded-md border bg-popover px-2.5 py-1.5 text-[12px] shadow-md" style={{ left: hover.x + 14, top: hover.y + 14 }}>
          <p className="font-medium leading-[1.35]">{hover.node.label}</p>
          <p className="tabular mt-0.5 text-muted-foreground">
            {[hover.node.type === "paper" ? ROLE_TEXT[hover.node.role ?? "related"] : TYPE_TEXT[hover.node.type], hover.node.year, hover.node.cited_by_count !== null && `cited ${hover.node.cited_by_count}×`].filter(Boolean).join(" · ")}
          </p>
        </div>
      )}

      <div className="absolute bottom-3 right-3 flex flex-col overflow-hidden rounded-md border bg-card">
        <Button size="icon" variant="ghost" className="size-8 rounded-none" aria-label="Zoom in" onClick={() => zoomBy(1.4)}><Plus aria-hidden /></Button>
        <Button size="icon" variant="ghost" className="size-8 rounded-none border-y" aria-label="Zoom out" onClick={() => zoomBy(1 / 1.4)}><Minus aria-hidden /></Button>
        <Button size="icon" variant="ghost" className="size-8 rounded-none" aria-label="Fit the whole graph" onClick={() => setUserView(null)}><Maximize2 aria-hidden /></Button>
      </div>
    </div>
  );
}

export { ROLE_TEXT, TYPE_TEXT };
