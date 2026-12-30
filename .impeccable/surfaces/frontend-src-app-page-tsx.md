---
version: 1
slug: "frontend-src-app-page-tsx"
primary_target: "frontend/src/app/page.tsx"
related_targets: ["frontend/src/app/layout.tsx"]
---

# App shell + Search (steps 1-2)

Scope: the web app shell (sidebar, themes, command palette, sign in / sign up, API client) and the Search screen. Mode: Operate.
Audience: students working through a thesis or review in long study sessions, mostly on a laptop, sometimes a phone.
Task: ask a research question, watch papers arrive, read a checked answer whose every statement shows its quote and evidence
strength, and save papers to a project. States that matter: empty, streaming (papers first, answer later), answered,
insufficient evidence (with reasons), AI unavailable (with reasons), retrieval failed, signed out.
Constraints: WCAG 2.2 AA, keyboard-first, phones, light + dark themes; Next.js + TypeScript + Tailwind + shadcn/ui.
Unresolved: final product name, logo and brand colours (working name PaperLens; the user approves these later).

## Direction contract

THESIS: A calm, dense neutral workspace in the Linear manner where the only colour that speaks is evidence certainty; it refuses
the category default of a chat bubble stream and of colourful badges on every row.
OWN-WORLD: Near-black neutral steps (#0e0f12 ground, #121317 panels, #1c1e23 one-pixel seams) mirrored by a light theme of white
and soft greys; one certainty teal used only for certainty circles and quote rules; one restrained blue only for actions;
system UI sans at small, tight sizes with tabular figures; numbered papers (P01...) in dense 38px rows.
STORY: The student asks a question, sees papers arrive within seconds, then reads a short summary of findings in which every
statement carries its quote, its paper number and its certainty, and trusts it enough to save the papers and move on.
FIRST VIEWPORT: Left sidebar 220px (mark, Ctrl+K jump field, Search, Dashboard, Projects with counts); centre: 44px header, the
question field, a summary-of-findings box (statements with quote strips left, certainty panel right), then the dense numbered
paper list with a strength filter; right: a 360px persistent detail panel for the selected paper with Save to project as the
single blue action.
FORM: grounded direction "Quiet Findings" (the user's steer: mix of Summary of Findings and Graphite Panels, moved closer to
Linear); seed: 12ba70d95c713f28. Signature interaction: certainty circles plus a strength filter that dims weaker evidence across
the answer and the list at once; motion is a short fade-in as streamed papers and the answer arrive.
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
