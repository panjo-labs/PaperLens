# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Next.js (App Router) + TypeScript + Tailwind CSS + shadcn/ui (Radix underneath), in `frontend/`, talking to the FastAPI backend in
`backend/` (default `http://localhost:8000`). Chosen by the user (2026-12-30). Deploy target named in the spec: Render.

## Users

Primarily students (undergraduate and postgraduate) writing theses, coursework, literature reviews and projects, often new to
systematic searching; researchers and faculty are secondary. Initial literature focus: health and physiotherapy, but any field.
They work mainly on a laptop, sometimes on a phone, usually in focused study sessions and under deadlines.

## Product Purpose

An evidence-first research assistant: a question goes to PubMed and Crossref, papers are deduplicated and ranked, structured
evidence is extracted from each abstract, and an open-weight model writes a short answer in which every statement quotes the paper
it rests on and is checked by code and by a second model pass. Students organise papers into projects, compare papers, see what a
set of papers did and did not study (evidence map), manage citations, and explore the research network around their papers.
Success: a student can trust what they read here enough to cite it, because every statement shows its source text.

## Positioning

Evidence first, never invented. Every claim shows the exact quote and paper behind it, the strength of that evidence (systematic
review or meta-analysis > randomized trial > other), and an honest "cannot answer" with reasons when the evidence is not there.
Interpretations are labelled as interpretations. "Not found in the abstract" is never presented as "not studied".

## Operating Context

Search and streamed answers (papers first, then the checked answer), projects with a working list (status, notes, tags), tasks and
recent activity on a dashboard, comparison of 2-4 papers (extraction table + author-stated gaps + checked analysis), evidence map,
citation manager (APA 7, Vancouver, BibTeX, RIS), and a per-project research network from OpenAlex (papers, researchers, journals,
institutions). Backend endpoints are documented in `backend/README.md` and `ARCHITECTURE.md`.

## Capabilities and Constraints

- Free AI tier limits: about one checked answer per minute; the UI must handle "AI service busy" states gracefully.
- Answers arrive by Server-Sent Events (`POST /research/stream`): papers at about 7 s, the verified answer a few seconds later.
- Abstracts only (no full texts); about a third of papers have no abstract.
- Accounts are email + password with bearer tokens; no password reset by email yet.

## Brand Commitments

Working name: PaperLens (from the repository). The name, logo and brand colours are not decided: ask the user before choosing them.
Style references named by the user (craft bar, not to be copied in look, logo or wording): Linear (primary: minimal, calm, dense
but readable; left sidebar; list + persistent right-hand detail panel; Ctrl+K command palette; keyboard shortcuts; subtle colour,
strong typography), Zotero (Citations tab layout), Elicit (extraction tables), Consensus (evidence strength at a glance), scite
(claim + supporting quote), Litmaps (timeline citation map), Obsidian (graph search, filter, zoom).

## Evidence on Hand

Real data comes from the live backend (PubMed, Crossref, OpenAlex). No testimonials, user counts, logos or press exist; none may be
invented.

## Product Principles

1. Show the source: every AI statement carries its quote and paper; nothing AI-written is presented as fact.
2. Honest absence: "not found", "cannot answer" and "AI unavailable" are first-class states with their reasons, never hidden.
3. Evidence strength is always visible, so a student can weigh a meta-analysis against a single small study.
4. Keyboard-first and calm: dense, readable working screens for long study sessions.

## Accessibility & Inclusion

WCAG 2.2 AA. Keyboard-first (command palette and shortcuts, visible focus). Works on phones. Light and dark themes.
