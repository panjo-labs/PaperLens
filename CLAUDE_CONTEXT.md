# CLAUDE_CONTEXT.md

Persistent context for future Claude Code sessions. It was written by inspecting the repository (code, tests, docs, evaluation
files, git), not from conversation memory. If this file and the code disagree, **the code wins**: verify, then fix this file.
Snapshot date: 2026-12-28 (Slices 1-4 pushed; Slices 5, 5b and 6 built, tested and evaluated once, UNCOMMITTED). Detailed designs live in `ARCHITECTURE.md`; open issues in `TODO.md`; requirements in `PROJECT_SPEC.md`.

## 1. Project identity

- **Name:** PaperLens (GitHub: `panjo-labs/PaperLens`). Inside the repo the product is called **"Evidence-first Research Assistant"**
  (spec, architecture); the Python package is `research-assistant-backend`. The string "PaperLens" appears nowhere in the code or docs.
- **What it does:** takes a natural-language research question, searches academic literature (PubMed, Crossref), returns de-duplicated,
  ranked papers, and extracts structured evidence from each. It can also write a cited answer with an open-weight LLM
  (Slice 5). Planned (not built): comparison, contradiction and gap detection, streaming, frontend, deployment.
- **Primary users (spec section 1):** university students, researchers, thesis writers, academic project teams. Initial domain: general
  academic research with strong early support for health/physiotherapy literature; the architecture must stay domain-agnostic.
- **Core principle (spec section 2): evidence first.** Every substantive claim must trace to retrieved evidence. Prefer "insufficient
  evidence" over a confident unsupported answer. Never fabricate papers, citations, DOIs, findings, statistics, authors or gaps.
- **Current development objective:** Slice 5 (cited synthesis) is built and was **evaluated live once** (section 6b), awaiting the user's review.
  Before that: Slice 4 (open-weight model for evidence extraction) is built and was **evaluated live once** (section 6);
  the open decision is whether the model may add values at all, given it added 4 fabricated values on 10 papers (see section 10).

## 2. Current architecture (as implemented)

```text
Frontend                       NOT IMPLEMENTED
    |
FastAPI  (app/main.py, app/api/research.py)       POST /research, GET /health
    |
Research Orchestrator  (app/services/orchestrator.py)
    |-- 1 Query Processor     app/services/query_processor.py   deterministic, no LLM
    |-- 2 Academic Search     PubMed + Crossref searched CONCURRENTLY (asyncio.gather), each with its own time budget
    |       |-- PubMed        app/providers/pubmed.py + pubmed_parser.py      (esearch -> efetch, XML)
    |       |-- Crossref      app/providers/crossref.py + crossref_parser.py  (/works JSON)
    |       (shared: providers/http.py retry/timeout, providers/rate_limit.py, providers/base.py interface)
    |-- 3 Deduplicator        app/services/deduplicator.py
    |-- 4 Paper Ranker        app/services/ranker.py            lexical baseline
    `-- 5 Evidence Extraction app/services/evidence/            rule-based for every paper, then (optional) the model
            |                                                    fills gaps for the top-N papers that have an abstract
    `-- 6 Cited Synthesis     app/services/synthesis.py         (optional) ONE model request over the top-k papers with an abstract;
            |                                                    each claim kept only if its citations check out
            v
    LLM provider  app/llm/  (LLMProvider -> OpenWeightLLMProvider, OpenAI-compatible HTTP)   run live with gpt-oss-20b on Groq (2026-12)
```

Order inside `ResearchOrchestrator.research` (see its numbered comments): process question -> search providers concurrently ->
combine in provider order (PubMed first) -> deduplicate -> rank -> extract evidence -> synthesize -> `ResearchResponse`.
`provider_ranks` is stamped on each paper right after its provider returns. Evidence is a **separate** dict keyed by paper id.

Layout (`backend/`): `app/{api,schemas,providers,services}`, `tests/` (+ `tests/fixtures/`), `evaluation/`, `pyproject.toml`,
`.env.example` (keys only: `NCBI_EMAIL`, `NCBI_API_KEY`, `CROSSREF_MAILTO`). No frontend directory, no database, no deployment files.

## 3. Completed slices

Commits are on `main` (see section 11). Hashes verified with `git log`.

### Slice 1: question -> PubMed -> `Paper[]` (commit `d612a76`, pushed)
- **Purpose:** the first vertical slice and the spec's first milestone.
- **Built:** `Paper` model; query processor (drops question/prompt words, keeps acronyms like WHO/US, strips operators); PubMed esearch (`sort=relevance`,
  retmax 20) then efetch; `defusedxml` parser (structured abstracts keep labels, missing abstract is `None`, dates keep PubMed's precision,
  collective authors, DOI taken only from the article's own IDs, not its reference list); `POST /research`.
- **Decisions:** `Paper.id = "pubmed:<PMID>"`; one shared `httpx.AsyncClient`; 10 s per-request timeout; one retry on 429/5xx honoring `Retry-After`
  (capped 5 s); NCBI `tool`/`email`/optional API key; request-rate limiter (3/s, 10/s with key); 18 s per-provider time budget; settings validated.
- **Verified by:** unit tests with recorded real PubMed XML fixtures plus mocked-HTTP provider and end-to-end API tests.

### Slice 2A: Crossref as a second provider (commit `e82ad67`, pushed)
- **Built:** `CrossrefProvider` and defensive parser (JATS abstracts to plain text, partial dates, org authors, missing DOI/title -> record skipped,
  filter `type:journal-article`); shared `ProviderHttp` extracted from PubMed; providers run concurrently; failures degrade per provider.
- **Response contract:** `provider_status` per provider; HTTP 200 on partial failure, 502 only if every provider fails.
- **Also in this commit:** plain-language comments across `app/`, and a fix so abstract cleaning is linear-time on malformed markup.
- **Verified by:** recorded real Crossref fixture, mocked failure/timeout/429 tests, mutation checks that sequential execution fails the concurrency tests.

### Slice 2B: deduplication and ranking (commit `81c423f`, pushed)
- **Deduplicator:** union-find over keys, O(n): normalized DOI, then PMID (from `source_ids`), then exact normalized title **only for records with neither**.
  Merge keeps the first record's id and the most complete metadata; `Paper.source_ids` records provenance.
- **Ranker:** `0.75 x title coverage + 0.25 x abstract coverage` over non-stopword terms (plural folding, abstract credit capped at 3 mentions); deterministic
  tie-breaks (score, has abstract, newer date, id); result in `Paper.rank_score`. Documented as a retrieval heuristic, not scientific relevance.
- **Evaluation:** `backend/evaluation/` (10 questions, frozen provider snapshot `pools.json`, 80 judged-relevant papers). Result: ranker is **about equal to
  PubMed's own order** (means baseline vs ranked: recall@5 0.26/0.28, recall@10 0.43/0.48, recall@20 0.74/0.64, MRR 0.71/0.63; `evaluation/RESULTS.md`).

### Provider rank preservation (commit `af40a9c`, pushed)
- `Paper.provider_ranks` e.g. `{"pubmed": 3, "crossref": 12}`: each provider's own position, kept through combine -> dedup (best rank per provider on merge)
  -> ranking. **Stored but not used for ordering**; intended for future rank fusion. Tests: `tests/test_provider_rank_preservation.py`.

### Slice 3: evidence extraction (commit `75cb424`, pushed; see section 5)
- Also committed separately: `7cad0af` fixes Crossref abstracts whose paragraph tags were entity-encoded (`&lt;p&gt;`).

### Slice 4: open-weight model for evidence extraction (commits `faeaeed`, `5413b18`, `4a8952a`, `db3b3ff`, pushed; see sections 5 and 6)
- **Built:** `app/llm/` (`LLMProvider` protocol, `LLMError` kinds, `OpenWeightLLMProvider` for any OpenAI-compatible chat-completions endpoint);
  `app/services/evidence/llm_extractor.py` (prompt, strict JSON schema, **quote-based verification**); `hybrid.py` ("fill the gaps" merge);
  orchestrator stage for the top-N papers with abstracts; `provider_status["llm"]`; settings (`LLM_*`, `EVIDENCE_LLM_TOP_N`);
  `Evidence.llm_fields`; evaluation harness + live smoke script; a third gold set (`evidence_llm_holdout.json`).
- **Decisions:** model `openai/gpt-oss-20b` (Apache 2.0, 21B total / 3.6B active) via Groq's OpenAI-compatible endpoint is the *recommendation*, chosen from provider docs
  (strict JSON-schema output, speed, price), **not from testing**; the code names no vendor and is configured only by env vars; one request per paper, concurrent,
  not batched; defaults top-N 5, model timeout 20 s, stage budget 30 s, 20 requests/s spacing; the model stage is optional and off unless configured.
- **Verified by:** mocked-HTTP provider tests, a hallucinating-model simulation (16 kinds of fabrication, all rejected), a faithful-model replay over all 263 snapshot abstracts
  with text (0 wrongful rejections), pipeline and API tests with a mocked endpoint, and a live run of the real pipeline against a lying stand-in endpoint (75 records, all identical
  to rules-only). **Measured live on 2026-12-24** (section 6): hybrid 69/80 vs rules 62/80, 4 fabricated vs 0; median 1.11 s per request.
- **Slice 3 bugs found and fixed on the way:** "1,422 articles" was read as 422; sentences with no space after the full stop did not split; a review's design inferred from a section
  heading cited the wrong sentence. Request spacing default raised from 5 to 20 per second (it cost 0.9 s).

## 4. Current state

- **Works (verified by tests and live runs):** the full pipeline above through `POST /research`, including evidence. A live run on four questions returned
  evidence for every paper, with ids/order consistent with `papers`, in about 3.3-4.1 s per request.
- **Tests:** **812 tests collected** (740 before Slice 5); all passed on 2026-12-25. 740 passed on 5 repeat runs (2026-10) and on 2026-12-24 after the local packages were upgraded (FastAPI 0.141, Starlette 1.6).
  On 2026-12-24 `defusedxml`, `pytest-asyncio` and `respx` were missing from the local Python and were reinstalled from the project's declared dependencies.
  By file: evidence_extractor 120, llm_extractor 82, crossref_parser 78, llm_provider 68, deduplicator 49, synthesis 48, pubmed_provider 41, llm_pipeline 36, ranker 30,
  pubmed_parser 30, crossref_provider 25, evidence_schema 24, evidence_evaluation 19, query_processor 18, orchestrator 18, evidence_pipeline 18, provider_rank_preservation 17,
  abstract_sections 17, synthesis_pipeline 16, research_integration 16, research_api 11, llm_evaluation 10, synthesis_evaluation 8, pipeline_performance 5, evaluation_dataset 5, rate_limit 3.
  All network is mocked (`respx`); no test needs the internet and **no test ever calls a real model**. All runs were on **Python 3.10.11** (see section 9).
- **Evaluation status:** retrieval evaluation and evidence evaluation both exist and run offline (`python evaluation/run_eval.py`,
  `python evaluation/run_evidence_eval.py [--holdout] [--write]`). Results in section 5 and `evaluation/*RESULTS.md`.
- **API endpoints (the only two defined in code):**
  - `POST /research` body `{"question": str (3-1000 chars)}` -> `question`, `queries_used`, `papers`, `provider_status` (retrieval providers, plus `llm` only when the model stage ran), `evidence`.
    Status: 200 (including zero results, one provider failing, or the model failing), 422 (bad body, or a question with no searchable terms), 502 (every provider failed; same body shape).
  - `GET /health` -> `{"status": "ok"}`.
- **Production dependencies** (`pyproject.toml`): fastapi, uvicorn, httpx, pydantic (v2), pydantic-settings, defusedxml. `requires-python = ">=3.11"`. **Slice 4 added none** (httpx is reused; no vendor SDK).
- **Dev/test dependencies:** pytest, pytest-asyncio (`asyncio_mode = "auto"`), respx.
- **Configuration (env vars, via `app/config.py`):** `NCBI_EMAIL` (required, fails fast), `NCBI_API_KEY`, `CROSSREF_MAILTO` (optional), plus tunables with
  validated bounds (`PUBMED_RETMAX` 1-100 default 20, `CROSSREF_ROWS` 1-100 default 20, `HTTP_TIMEOUT_SECONDS` default 10, `PROVIDER_TIME_BUDGET_SECONDS` default 18). Model settings (all optional):
  `LLM_BASE_URL` (https, or http only for localhost), `LLM_MODEL`, `LLM_API_KEY`, `LLM_RESPONSE_FORMAT`, `LLM_REASONING_EFFORT`, `LLM_TIMEOUT_SECONDS` 20,
  `EVIDENCE_LLM_TOP_N` 5 (0 = off), `EVIDENCE_LLM_TIME_BUDGET_SECONDS` 30, `LLM_MAX_CONCURRENCY` 4, `LLM_REQUESTS_PER_SECOND` 20.
  Never commit `.env`; it is gitignored and none exists in the repo.
- **Known limitations:** section 9.

## 5. Evidence extraction (Slice 3)

**Deterministic by default.** The rule-based extractor uses no model and no network. Since Slice 4 an OPTIONAL open-weight model can fill fields the rules left unavailable for the top-N papers; every model value is verified against the paper's text first (section 6).

- **Schema** (`app/schemas/evidence.py`). `Evidence`: `paper_id` (required, non-blank), `extractor` (e.g. `rule-based-v1`),
  `abstract_status` in {`present`, `empty`, `missing`}, and fields `study_design`, `population`, `sample_size` (`participants`, `studies`), `intervention`,
  `comparator`, `outcomes` (list), `findings` (sentences with `kind` result/conclusion/unclassified plus verbatim `statistics`), `limitations` (list).
  Every field has `status`: **`stated`** (in the abstract), **`inferred`** (from the title only; used for study design and population),
  **`unavailable`**. Validators enforce: unavailable fields are empty; stated/inferred values must cite a `SourceSpan`; stated cites only the abstract, inferred only the title;
  counts >= 1; `study_design` from a fixed vocabulary (15 labels, e.g. randomized controlled trial, systematic review with meta-analysis, cohort study, study protocol).
- **Meaning of unavailable:** "not found", never "absent". A missing comparator is not "no comparator". Missing data is never negative evidence.
- **Interface** (`app/services/evidence/base.py`): `EvidenceExtractor` Protocol with `name` and `async extract(paper) -> Evidence` (async so a model-backed extractor can drop in).
  The orchestrator discards evidence whose `paper_id` does not match the paper and skips (logs) a paper whose extraction raises; absent from `evidence` means failed, never guessed.
- **Method** (`app/services/evidence/rule_based.py`, `RuleBasedEvidenceExtractor`): conservative phrase patterns; first match wins; ambiguity becomes unavailable.
  Examples: designs checked in priority order (reviews before trials, so a review that includes RCTs is not called an RCT; "cross-sectional area" is not a design;
  background-only mentions ignored); participants prefer "N patients" over per-group `n =`, ignore subsets ("42 completed", "288 interested"), and are never summed;
  number words ("Seventy-five", "Thirteen") are read but a lone "one".."nine" is not; intervention/comparator/outcomes come from labelled sections or explicit phrases
  ("effect of X on Y", "compared with Z", "outcomes were ..."), only from aim/method sentences, never from results; outcome lists split only on commas; statistics copied verbatim
  (p-values, 95% CI, effect-size letters, percentages; middle-dot decimals accepted); limitations only when the text names a limitation of the study.
- **Sentence splitting** (`app/services/evidence/sections.py`): splits an abstract into labelled sections (`BACKGROUND:`, `DESIGN, SETTING, AND PARTICIPANTS:` etc.; a label must look like a
  heading) and sentences, handling abbreviations ("vs.", "e.g.", initials) and decimals; every `Sentence` has offsets such that `abstract[start:end] == text`.
- **Source traceability:** each value cites the verbatim sentence, its section label, and real offsets into `Paper.abstract` / `Paper.title`; offsets are never invented.
  Audit result: 0 values absent from their cited text across all 389 snapshot papers (1,731 values) and across 152 live papers (545 values).
- **Missing data:** `abstract_status` separates `missing` (no abstract), `empty` (blank) and `present`. No abstract means only title-inferred design/population are possible.
- **API decision:** evidence is a **separate collection keyed by paper id** (not embedded in `Paper`); rationale in `ARCHITECTURE.md` section 13.4.
- **Evaluation data** (`evaluation/`): `evidence_gold.json` (development, 10 papers, seed 2026) and `evidence_holdout.json` (8 papers, seed 7001, disjoint); expected values were written from
  the text before running the extractor; `run_evidence_eval.py` scores per field (correct / correct-null / missed / wrong / fabricated). `tests/test_evidence_evaluation.py` guards the data.
- **Results (`evaluation/EVIDENCE_RESULTS.md`):**
  - Development set, first run: 51/80 fields (64%). Holdout, first run before any fix to it: **47/64 (73%), the only unbiased estimate**.
  - Current extractor: development 61/80 (76%), holdout 52/64 (81%); both are **tuned on those papers and optimistic**. Statistics recall 100% on both.
  - Weakest fields: outcomes, comparator, intervention. Field unavailability on 263 snapshot papers with abstracts: limitations 90%, comparator 71%, outcomes 63%, sample size 60%.
- **Known accuracy limits:** indirect or abbreviation-defined wording, single-digit number words, ambiguous totals (screened/randomized/analysed), a design only named in the title.
  Expected values are one reviewer's reading (an AI assistant); they have not been independently reviewed. A fresh unseen set is needed before quoting a new accuracy.

## 6. Open-weight model (Slice 4: implemented, evaluated once on 10 papers)

Sources: `PROJECT_SPEC.md` (4.7, 6, 7), `ARCHITECTURE.md` sections 15-16, the code in `app/llm/` and `app/services/evidence/llm_extractor.py`.

- **Measured (2026-12-24, `openai/gpt-oss-20b` on Groq free tier, `json_object`, `reasoning_effort=low`, 10 never-tuned papers; `evaluation/LLM_EVIDENCE_RESULTS.md`):**
  rules 62/80 (78%, 0 fabricated); model alone 64/80; hybrid **69/80 (86%), 4 fabricated**. The verifier blocked all invented text (15 of 63 values rejected) but accepted
  4 verbatim **misreads** (article count as participants, a sentence as population, technology functions as outcomes, a debatable intervention). Median 1.11 s per request.
  Without `reasoning_effort=low` answers were cut off at 1,500 tokens; top-N 5 exceeds the free tier's 8,000 tokens/minute (3 of 5 papers rate-limited per `/research`).
  The holdout has now been seen: verifier changes need a new gold set. `json_schema`, other models and paid tiers are unmeasured.
- **Model in use:** `openai/gpt-oss-20b` (open-weight, Apache 2.0) on Groq, `LLM_BASE_URL=https://api.groq.com/openai/v1`; set `LLM_REASONING_EFFORT=low`.
  Replacing it is a settings change; any open-weight model behind an OpenAI-compatible chat-completions endpoint works. The spec lists *self-hosting* an LLM as a non-goal, so use hosted inference.
- **Where it enters:** after rule-based evidence exists for every paper, the top `EVIDENCE_LLM_TOP_N` papers that have an abstract are sent (one concurrent request each). `LLMProvider` is the only thing
  the rest of the app imports; `OpenWeightLLMProvider` is the only file that knows an API's wire format.
- **What it does:** proposes values for study design, population, sample size, intervention, comparator, outcomes, findings and limitations, each with a **verbatim quote**.
- **Grounding (the key design):** the code locates each quote itself (real offsets), keeps a value only if the quote supports it (value text inside the quote; numbers inside the quote, not group sizes or
  subsets; design wording matches; no negation; real limitation wording), and otherwise leaves the field `unavailable`. Statistics are never taken from the model. Verified values fill gaps only; rule values win
  and disagreements are logged. `Evidence.llm_fields` and `extractor` record what came from the model.
- **What it must NOT do:** be the source of truth; invent papers, citations, DOIs, findings, statistics, authors or gaps; use outside knowledge; fill a field the text does not state; run on papers without an
  abstract; affect retrieval. A model failure leaves papers and rule-based evidence untouched and shows up as `provider_status["llm"]`.
- **Not implemented yet:** comparison, gap and contradiction detection, streaming (synthesis is Slice 5, section 6b).

## 6b. Cited synthesis (Slice 5: implemented, evaluated once; UNCOMMITTED)

Sources: `ARCHITECTURE.md` section 17, `app/services/synthesis.py`, `app/schemas/synthesis.py`, `backend/evaluation/SYNTHESIS_RESULTS.md`.

- **Design:** one model request per question over the top `SYNTHESIS_TOP_K` (8) papers with an abstract, labelled P1..Pk (the model never sees ids, DOIs or
  authors). It returns claims (`direct` / `synthesis` / `inference`) citing labels with verbatim quotes. Code keeps a claim only if every label exists, every quote is
  in the cited paper (exact or same words ignoring spacing/case/dash variants), every number appears in a quote, and a `synthesis` claim cites 2+ papers; otherwise the
  claim is dropped (never repaired). No surviving claim, or the model saying so, gives `insufficient_evidence` with a code-written `note`. No quotable papers = no request.
  The schema itself forbids uncited claims and citations outside `papers_considered`. Failure: `synthesis: null`, `provider_status["synthesis"]` error; 200/502 unaffected.
- **Measured 2026-12-25** (gpt-oss-20b, Groq free tier, `reasoning_effort=low`; 10 snapshot questions + 3 control cases): citation validity 13/13, controls 3/3 insufficient,
  0 failed requests; 41/70 claims kept as first measured (45 after the dash fix); **groundedness 34/45 supported (76%), 8 partly, 3 unsupported; the 90% target was not met**;
  all kept claims `direct` (no multi-paper synthesis survived); median 1.43 s per request. Judgments were made by the AI assistant and are not yet human spot-checked.
- **Same blind spot as Slice 4:** a real verbatim quote that does not support the claim's meaning passes every check (e.g. a review's objective cited as its finding).
- **Shared-code change:** `llm_extractor._locate` now treats Unicode dashes as `-` (found in this run); the Slice 4 re-grade is unchanged.

## 7. Architectural decisions (each supported by spec, docs or code)

- Async HTTP with one shared `httpx.AsyncClient`; per-request timeout plus a per-provider total time budget (spec section 8).
- PubMed uses esearch then efetch (efetch gives abstracts); XML parsed with `defusedxml`; results re-ordered to esearch's relevance order.
- Crossref is the second provider (spec 4.2); both sit behind `AcademicSearchProvider` (`providers/base.py`); the rest of the app sees only `Paper`.
- Graceful provider failure (spec 8, ARCHITECTURE 19): one provider failing never discards the other's papers; error messages are hand-written so API keys cannot leak.
- Deterministic ids: `pubmed:<PMID>`, `crossref:<DOI>`; merged papers keep the first record's id (PubMed leads) and list every record in `source_ids`.
- Dedup order DOI -> PMID -> exact title only for records with no DOI/PMID; a title never overrides conflicting DOIs (Cochrane versions share titles). No fuzzy matching.
- `provider_ranks` preserved for future rank fusion; not used yet.
- Lightweight lexical ranking, no ML. **No embeddings or vector database** (spec 4.5 forbids them unless evaluation shows a need).
- **No SQLite yet** (spec allows it; nothing needs persistence so far). **No SSE yet** (spec suggests it for generated responses; nothing is generated yet). No frontend yet.
- **No autonomous agents, no fine-tuning, no unnecessary infrastructure** (spec section 6 non-goals; ARCHITECTURE rules 10-12).
- Evidence-first: nothing is generated that is not traceable; **never fabricate missing evidence** (spec 2 and 4.7, ARCHITECTURE rule 8); unavailable beats a guess.
- Evidence is deterministic first, behind an interface; the model only fills gaps and every value it gives must be a verified quote (Slice 4). Measured once: +7 correct fields, +4 fabricated (10 papers).
- Model access is vendor-neutral configuration (OpenAI-compatible endpoint), one request per paper, top-N limited (default 5), concurrent, optional, and never on the retrieval path.

## 8. Important constraints for future sessions

1. Check the repository state (`git status`, source, tests) before acting; never rely on remembered conversation.
2. Do not start a new slice unless the user explicitly says so. Do not silently expand scope or implement future-slice features.
3. Do not add dependencies, databases, services or abstractions without answering the spec's four questions (section 14 of the spec).
4. Do not replace working architecture without a concrete, stated reason.
5. Never fabricate scientific evidence, citations, DOIs, statistics or findings, in code, tests, fixtures or evaluation data. Evaluation "relevant" papers must come from papers really retrieved.
6. Do not claim retrieval or extraction accuracy without measuring it; report which numbers are tuned (optimistic) and which are unbiased.
7. Preserve backwards compatibility of `POST /research` where practical (new fields additive).
8. Run the full test suite after changes (`pytest` in `backend/`) and say if anything fails.
9. Never delete or weaken tests to make the suite pass. Fix the code, or explain a conflict to the user and narrow the change.
10. Keep all network I/O asynchronous with explicit timeouts; keep tests offline (mock with `respx`).
11. Do not add LLM calls where deterministic processing is sufficient; the LLM stays behind an interface.
12. Never commit secrets. Do not read or print `.env`; no API keys or emails in code, docs or fixtures.
13. Respect the "unavailable is not absent" rule when touching evidence code; every stated value must cite real text with real offsets.
14. Practical hazard: writing regexes with backslashes through shell heredocs has corrupted code before (it silently disabled patterns). Use the Edit/Write tools for regex code;
    `tests/test_evidence_extractor.py` has guards that fail on stray control characters in `rule_based.py`.
15. Do not commit or push unless asked.
16. Never remove or loosen the quote verification in `llm_extractor.py` to make a model look better; a rejected field is the system working. Do not report any model accuracy, hallucination or latency figure that was not actually measured; mark simulated or stand-in measurements as such.
17. Never put an API key in code, tests, docs, fixtures or saved runs (`llm_runs/` stores model output only). Use environment variables.

## 9. Known issues / TODO (summary; details in `TODO.md`)

- **Model:** adds verbatim misreads the verifier cannot catch (4 in 10 papers); top-N 5 does not fit Groq's free tier; only 10 papers and one model measured.

- **Python version:** only Python 3.10.11 has been available; every test run used it, while `pyproject.toml` requires `>=3.11`. 3.11+ is **untested**. Timing tests have only run on Windows.
- **No deployment config** (`render.yaml`, `.python-version`); Render is the spec's target.
- **Retrieval:** the lexical ranker is only about as good as keeping PubMed's order (section 3); the judged set is one reviewer's reading and skewed toward PubMed (59 of 80 relevant papers); two records of one
  paper with different DOIs are not merged.
- **Missing abstracts:** about a third of papers have none (126 of 389 unique snapshot papers; 58 of 152 in a live run); Crossref rarely supplies abstracts; their evidence is mostly unavailable.
- **Evidence:** honest accuracy about 73% of fields on unseen papers; weak on outcomes/comparator/intervention; fresh unseen evaluation set needed.
- **Payload/latency:** evidence is about 55-60% of the response (80-120 KB for ~40 papers); extraction adds roughly 100-150 ms per request (about 3-5 ms per paper) and runs on the event loop.
- **Repo hygiene:** no `.gitattributes` (LF/CRLF warnings); `evaluation/pools.json` is about 800 KB; Starlette `TestClient` deprecation warning.
- **Query processing:** quotes/brackets/field tags are stripped; lowercase `or`/`not` stay as literal words.

## 10. Current milestone

- **CURRENT (900 tests pass, all UNCOMMITTED):**
  - Slice 5 cited synthesis, evaluated once (section 6b: 76% of claims supported on the dev set).
  - Slice 5b hardening (ARCHITECTURE 17.7, 18.1): second-pass verifier (fail closed), aim/null-result checks, relevance gate, evidence levels,
    code-written `reasons`, `unavailable` status, answer cache, `POST /research/stream` (SSE, verified answer sent whole), CORS (`CORS_ORIGINS`),
    `.env` anchored to `backend/`, Crossref entity/line-break fixes, reply retry. **Measured blind 2026-12-28: 82% supported
    (18/22), 0 unsupported, vs 69% (29/42) before; below the 90% target.**
  - Slice 6 `POST /compare` (ARCHITECTURE 14.4): rule-based table, author-stated gaps (quoted), verified differences + possible gaps
    (5-word quote minimum, full-abstract checker). 6-pair evaluation: 5 kept, 3 supported, 2 partly, 0 unsupported.
  - A frozen unseen test set exists: `evaluation/questions_test.json` + `pools_test.json` (t01-t10, controls tc01-tc02).
  - Slice 7 (ARCHITECTURE 20.1): SQLite (`DATABASE_PATH`), accounts (scrypt, hashed bearer tokens), projects + saved papers (status,
    notes, tags), tasks, activity, `GET /dashboard`, citation manager (APA 7, Vancouver, BibTeX, RIS). 959 tests pass.
  - Slice 8 (ARCHITECTURE 14.5): richer `/compare` table (groups; follow-up, quantitative, qualitative rows) and claim `topic`s incl.
    possible implications (must be worded as possibilities); research-gap conversation (`/projects/{id}/research-gap`, stored threads,
    message = not evidence, points checked). 978 tests pass. One live run each; one wrong gap point seen.
  - 2026-12-28 later: AI research-gap conversation REMOVED (user decision); replaced by `GET /projects/{id}/evidence-map` (code only).
    Comparison fixes (objective quotes allowed for describing studies, closing-bracket quote tolerance, rule-based details in the prompt);
    not re-measured live: Groq free-tier daily token limit (200k/day) exhausted. 985 tests pass.
  - 2026-12-28 later still: volume/issue/pages on `Paper` (PubMed, Crossref) used by all citation formats; failed-login limit,
    `POST /auth/password`, `DELETE /auth/me`. 992 tests pass. Not committed.
  - Slice 9 (ARCHITECTURE 20.2): research network from OpenAlex per project (papers/researchers/journals/institutions; author_of,
    cites, co_authored_with, published_in, affiliated_with, related_to), cached in `network_cache`; researcher profiles. 985 tests pass.
- **User decisions (2026-12-28, later):** build order = Slice 7 (done) -> richer comparison + research-gap conversation -> research network
  (3 views: Papers list+inspector like Linear, interactive Graph, Researchers like ResearchRabbit; one persistent detail panel; OpenAlex)
  -> quality control and tests. Citation formats: Vancouver (medical), APA 7 (general), BibTeX + RIS.
- **User decisions (2026-12-28):** simple accounts (email + hashed password, SQLite) for the dashboard; build compare + gaps first (done), then
  working list + notes, then the citation/collaboration map (OpenAlex). Measurement of 5b was deferred by the user, not dropped.
- **NEXT (only if the user instructs):** see `TODO.md` "Next": measure 5b blind on the test set; evaluate /compare; accounts + working list;
  citation map; frontend.
- **Housekeeping pending:** commit Slice 5 after review; push when asked. `evaluation/llm_runs/` is tracked (raw answers, no secrets).

## 11. Git state (as of this snapshot)

- Branch `main`, remote `origin` = `https://github.com/panjo-labs/PaperLens.git`. Pushed through `db3b3ff` (Slice 4 live evaluation docs). **Slice 5 is uncommitted**:
  new `app/schemas/synthesis.py`, `app/services/synthesis.py`, `tests/test_synthesis{,_pipeline,_evaluation}.py`, `evaluation/run_synthesis_eval.py`,
  `evaluation/{SYNTHESIS_RESULTS,SYNTHESIS_RUN}.md`, `evaluation/synthesis_judgments.json`, a synthesis run in `evaluation/llm_runs/`; edits to `config.py`, `main.py`,
  `orchestrator.py`, `api/research.py`, `schemas/research.py`, `llm_extractor.py` (dash tolerance), two existing tests (see below), `live_smoke_llm.py`, docs and `.env.example`.
  `backend/.env` holds the user's key and is git-ignored.
- Verify with `git status` and `git log origin/main..HEAD`; the code wins over this file.
- Existing tests: none removed or weakened (only parameter lists widened, and one overlap test replaced by a stricter three-set version). Slice 5: the response-keys test
  now expects the additive `synthesis` key and asserts it is null without a model; the Slice 4 API helper sets `synthesis_top_k=0` so those tests still count only
  extraction requests.

## 12. How a future Claude session should use this file

1. Read `CLAUDE_CONTEXT.md` (this file).
2. Read `PROJECT_SPEC.md`.
3. Read `ARCHITECTURE.md` (sections 13-17 matter most for upcoming work) and `TODO.md`.
4. Inspect the relevant source files before changing code (`app/services/orchestrator.py` is the pipeline's entry point).
5. Run `git status` and `git log --oneline -8`; compare with section 11.
6. Confirm the current slice/milestone with the user (section 10).
7. Do not assume any previous conversation exists.
8. Do not start the next slice unless explicitly instructed.

Commands (from `backend/`; a local `.venv` exists but is gitignored): `python -m pytest -q`; `uvicorn app.main:app --reload` (needs `NCBI_EMAIL` in the environment or `.env`);
`python evaluation/run_eval.py`; `python evaluation/run_evidence_eval.py --write`.
