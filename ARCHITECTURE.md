# Evidence-first Research Assistant Architecture

## Implementation status

This document is the design. See `TODO.md` for what is still to do, and `backend/evaluation/` for measured results.

| Slice | What | Status |
|---|---|---|
| 1 | Research question -> query normalization -> PubMed -> normalized `Paper[]` | done |
| 2A | Crossref provider; providers searched concurrently; graceful per-provider failure | done |
| 2B | Deduplication and lexical ranking; provider rank preserved (`provider_ranks`) | done (ranking is a documented baseline) |
| 3 | Structured evidence extraction (rule-based, no LLM) | done (see section 13) |
| 4 | Open-weight model for evidence extraction: `LLMProvider` abstraction, verified model extraction, hybrid merge, top-N limit | **code complete; evaluated live once** with `gpt-oss-20b` on Groq's free tier on 10 held-out papers (see 16.6) |
| 5 | Cited synthesis and citation validation (one model request per question; every claim's citations checked by code) | **code complete; evaluated live once** (see 17.6) |
| 5b | Answer hardening: second-pass verification, relevance gate, evidence levels, code-written reasons, `unavailable` status, answer cache, SSE `/research/stream`, CORS, `.env` path | **code complete and tested; NOT yet measured** (see 17.7) |
| 6 | `POST /compare`: side-by-side table, authors' stated gaps, verified differences and possible gaps | **code complete and tested; one live run** (see 14.4) |
| 7 | Accounts, projects with saved papers (status, notes, tags), tasks, recent activity, dashboard, citation manager (APA 7, Vancouver, BibTeX, RIS) | **code complete and tested** (see 20.1) |
| 8 | Richer comparison (parameters incl. follow-up, quantitative and qualitative results, possible real-world / academic implications) and the research-gap conversation | **code complete and tested; one live run each** (see 14.5) |
| 9 | Research network per project from OpenAlex: papers, researchers, journals, institutions and their links; researcher profiles | **code complete and tested; one live build** (see 20.2) |
| later | Contradiction detection, frontend, deployment | not started |

The implemented pipeline today:

```text
question -> query processor -> PubMed + Crossref (concurrent) -> deduplicate -> rank
         -> rule-based evidence for every paper
         -> [optional] open-weight model for the top-N papers with abstracts: its VERIFIED answers fill gaps
         -> [optional] cited synthesis: ONE model request over the top-k papers; claims kept only if their citations check out
         -> JSON
```

Both model stages are optional: with no `LLM_BASE_URL` / `LLM_MODEL` configured the application behaves as it did after
Slice 3, plus a `"synthesis": null` key in the response.

## 1. Architecture Overview

The application follows a layered research pipeline:

```text
┌──────────────────────────────┐
│           Frontend           │
│      React / Next.js         │
└──────────────┬───────────────┘
               │
               │ HTTP / SSE
               ↓
┌──────────────────────────────┐
│           FastAPI            │
│        API Layer             │
└──────────────┬───────────────┘
               │
               ↓
┌──────────────────────────────┐
│    Research Orchestrator     │
│                              │
│  Coordinates the workflow    │
└──────────────┬───────────────┘
               │
       ┌───────┼────────┬──────────────┐
       ↓       ↓        ↓              ↓
   Query    Academic   Paper        Evidence
 Processor   Search    Ranker       Extractor
              │
         ┌────┴─────┐
         ↓          ↓
      PubMed     Crossref
               │
               ↓
        Research Analysis
        ├── Comparison
        ├── Gap Detection
        └── Contradiction Detection
               │
               ↓
        LLM Provider
               │
               ↓
        Open-weight Model
               │
               ↓
     Grounded Research Response
               │
               ↓
          Citations
```

---

## 2. Architectural Principle

The architecture is **evidence-first**.

The LLM should not independently determine the factual basis of an answer.

Instead:

```text
Search
  ↓
Retrieve evidence
  ↓
Structure evidence
  ↓
Analyze evidence
  ↓
Generate synthesis
  ↓
Validate citations
```

The model is primarily responsible for interpreting and synthesizing retrieved evidence.

---

## 3. Frontend

### Responsibility

The frontend provides the user-facing research interface.

Primary responsibilities:

* Research question input
* Search initiation
* Display retrieved papers
* Display evidence
* Display citations
* Display study comparisons
* Display research gaps
* Display conflicting findings
* Stream generated responses
* Allow users to inspect source papers

### Suggested Technology

```text
React / Next.js
Tailwind CSS
```

The frontend should remain relatively thin.

Research logic should live in the backend rather than being duplicated in frontend code.

---

## 4. FastAPI Layer

### Responsibility

FastAPI provides the application API.

Possible endpoints:

```text
POST /research
GET  /papers/{id}
POST /compare
POST /synthesis
GET  /health
```

The exact API surface may evolve during implementation.

The API layer should handle:

* Request validation
* Response schemas
* Authentication if added later
* Streaming responses
* HTTP error handling

It should not contain complex research logic.

---

## 5. Research Orchestrator

The Research Orchestrator is the central application service.

Its responsibility is to coordinate:

```text
Query Processing
       ↓
Academic Search
       ↓
Deduplication
       ↓
Ranking
       ↓
Evidence Extraction
       ↓
Research Analysis
       ↓
LLM Synthesis
       ↓
Citation Validation
```

It should not become an autonomous agent system.

The orchestrator should execute a predictable workflow.

---

## 6. Query Processor

### Input

Natural-language research question.

Example:

```text
Does exercise therapy improve pain and function
in people with chronic low back pain?
```

### Responsibilities

* Clean the input
* Identify the core research intent
* Generate useful search queries
* Preserve important terminology
* Avoid unnecessary query expansion

Possible future enhancements:

* PICO-style query extraction
* Query reformulation
* Domain-specific terminology expansion

These should not be required for the first working version.

---

## 7. Academic Search Layer

The academic search layer abstracts external literature providers.

```text
             Academic Search
                    │
          ┌─────────┴─────────┐
          ↓                   ↓
       PubMed              Crossref
          │                   │
          └─────────┬─────────┘
                    ↓
              Normalized Papers
```

### Design requirement

The rest of the application should not depend directly on PubMed or Crossref response formats.

Each provider should implement a common interface.

Conceptually:

```python
class AcademicSearchProvider:
    async def search(query: str) -> list[Paper]:
        ...
```

Provider-specific implementation details remain inside their respective modules.

---

## 8. PubMed

PubMed is the primary initial source for health and biomedical literature.

Responsibilities:

* Construct PubMed queries
* Execute API requests
* Parse responses
* Normalize metadata
* Handle failures and timeouts

Potential metadata:

```text
PMID
Title
Authors
Abstract
Journal
Publication date
DOI
URL
```

---

## 9. Crossref

Crossref provides broader academic coverage.

Responsibilities:

* Search Crossref
* Parse metadata
* Normalize results
* Handle missing fields
* Handle API failures

The Crossref implementation should produce the same internal `Paper` representation used by PubMed.

---

## 10. Common Paper Model

A provider-independent paper model should be used throughout the system.

Conceptual model:

```python
Paper:
    id
    title
    authors
    abstract
    journal
    publication_date
    doi
    source
    source_id
    url
```

Additional fields may be added when necessary.

The internal ID should be stable within a research session.

**As implemented**, `Paper` also carries three pipeline fields, all backwards compatible (they default to empty):

```text
source_ids       every provider record merged into this paper, e.g. ["pubmed:123", "crossref:10.1000/x"]
provider_ranks   each provider's own position for the paper, e.g. {"pubmed": 3, "crossref": 12}
rank_score       lexical relevance score 0-1 set by the ranker (None until ranked)
```

`provider_ranks` is stored but not yet used for ordering: it exists so a future ranker can fuse our score with each
provider's own relevance order (rank fusion). `rank_score` is a retrieval heuristic, not a measure of scientific quality.

---

## 11. Deduplication

Multiple providers may return the same paper.

Deduplication should occur before evidence extraction.

Preferred order:

```text
DOI
 ↓
Provider-specific identifier
 ↓
Normalized title
 ↓
Additional metadata
```

The system should preserve useful metadata from duplicate records rather than arbitrarily discarding it.

**As implemented** (`app/services/deduplicator.py`): records are grouped by normalized DOI, then PubMed ID, then exact
normalized title **only for records that have neither**. A title never overrides a trustworthy identifier, because
different papers can share a title (successive versions of a Cochrane review have the same title and different DOIs).
The merged paper keeps the first record's id and the most complete metadata, and lists every contributor in `source_ids`.
Known limit: two records of one paper that carry *different* DOIs are not merged.

---

## 12. Paper Ranking

Ranking should prioritize papers most relevant to the user's research question.

Initial ranking can use:

* Query/title relevance
* Abstract relevance
* Metadata
* Publication information
* Availability of an abstract

The first implementation should avoid complex machine-learning ranking systems unless evaluation demonstrates that they are required.

**As implemented** (`app/services/ranker.py`): `0.75 x title coverage + 0.25 x abstract coverage` over the question's
non-stopword terms. On the 10-question evaluation it performed about the same as simply keeping PubMed's own order
(see `backend/evaluation/RESULTS.md`), so it is a baseline, not a finished ranker.

---

## 13. Evidence Extraction

Evidence extraction converts papers into structured research information.

Conceptual model:

```text
Paper
 │
 ↓
Evidence Extractor
 │
 ├── Study Design
 ├── Population
 ├── Sample Size
 ├── Intervention / Exposure
 ├── Comparator
 ├── Outcomes
 ├── Findings
 └── Limitations
```

Evidence should retain a reference to its source paper.

Example:

```text
EvidenceRecord
    paper_id
    study_design
    population
    sample_size
    intervention
    comparator
    outcomes
    findings
    limitations
```

Missing information should remain missing.

### 13.1 The evidence contract (as implemented)

Defined in `app/schemas/evidence.py`. This is what later slices (comparison, contradiction and gap analysis, cited
synthesis) read, so it is deliberately strict.

**Every field says how we know it** (`FieldStatus`):

| Status | Meaning |
|---|---|
| `stated` | the value is written in the paper's **abstract** |
| `inferred` | not in the abstract, but derivable from metadata (the **title**); only allowed for study design and population |
| `unavailable` | we could not establish it |

`unavailable` means **"not found"**, never **"the paper has none"**: an unavailable `comparator` does not mean "there was
no comparator". Missing information is never treated as negative evidence.

**Validators enforce the rules**, so a malformed record cannot exist: an `unavailable` field must be completely empty; a
`stated` or `inferred` value must cite the text it came from; `stated` may only cite the abstract and `inferred` only
the title; counts must be positive; study design must come from a fixed vocabulary.

**Source traceability.**

* `Evidence.paper_id` is required (the canonical `Paper.id`). Evidence cannot exist without a paper.
* Every value cites a `SourceSpan`: the **verbatim sentence** it was taken from, the abstract section label if the abstract
  was structured (`METHODS`, `RESULTS`...), and **real character offsets** into `Paper.abstract` / `Paper.title` such that
  `paper_text[start:end] == span.text`. Offsets are never invented: a future extractor that cannot say where a span is
  leaves both `None`.
* Values are copied from the text, never paraphrased. Statistics are copied as written (`"p < 0.001"`, `"95% CI 0.2 to 0.8"`)
  and never computed or interpreted.
* `abstract_status` separates `present`, `empty` (supplied but blank) and `missing` (no abstract).

Fields: `study_design`, `population`, `sample_size` (`participants` and `studies`, each stated or null, never summed or
guessed), `intervention`, `comparator`, `outcomes` (a list), `findings` (sentences of results/conclusions, each with its
statistics), `limitations` (explicit statements about the study only).

### 13.2 Extractor interface

```python
class EvidenceExtractor(Protocol):
    name: str
    async def extract(self, paper: Paper) -> Evidence: ...
```

The method is `async` although the first implementation does no I/O, so that a model-backed extractor (a later slice)
can replace it without changing the pipeline. Anything implementing the protocol must obey the contract in 13.1. The
orchestrator also checks that the returned `paper_id` matches the paper it asked about and discards evidence that does not.

### 13.3 The first implementation: rule-based, no model

`RuleBasedEvidenceExtractor` (`app/services/evidence/`) uses explicit phrase patterns over the abstract's sections and
sentences. It is **deliberately conservative**: a missed value is acceptable, a wrong one is not, so anything ambiguous
becomes `unavailable` (for example several competing participant counts, group sizes that would have to be added, or a
count that describes a subset such as "42 completed").

Measured on hand-read abstracts (`backend/evaluation/EVIDENCE_RESULTS.md`): about **73% of fields correct on unseen papers**,
**0 values** absent from their cited text across all 389 snapshot papers, and the weakest fields are `outcomes`,
`comparator` and `intervention`. Deterministic extraction is **insufficient** where abstracts name things indirectly
("a webinar series ... for its feasibility"), define abbreviations ("group C received only SE"), or give counts as
single-digit words ("five trials"). That gap is what the optional model-backed extractor (Slice 4, section 16) is for; whether it actually closes it is not yet measured.

### 13.4 API design decision: separate collection, not embedded in `Paper`

`POST /research` returns evidence as a **separate collection keyed by paper id**, next to `papers`:

```text
{ "papers": [Paper, ...], "evidence": { "<paper id>": Evidence, ... }, "provider_status": {...}, ... }
```

Why separate, not an `evidence` field on `Paper`:

1. **`Paper` is a provider-neutral retrieval record.** Evidence is derived analysis; embedding it would couple the two,
   and every future analysis (comparison, gaps) would then want a place on `Paper` too.
2. **Evidence has a different lifecycle.** It is produced after ranking, by an extractor that will change (rules, then a
   model), may fail per paper, and may be regenerated without re-retrieving anything.
3. **Failure isolation.** If extraction fails for one paper it is absent from `evidence`; the paper itself is unaffected.
   An embedded field would force a placeholder, and a placeholder looks like data.
4. **Backwards compatible.** Existing consumers of `papers` see no change; `evidence` is an additive key.

The cost is that a client joins the two by id, and that evidence is about 55-60% of the response size (roughly 80-120 KB
per request for ~40 papers). If that matters, the next step is an opt-in or a top-N limit, not embedding.

---

## 14. Research Analysis

Research analysis operates on structured evidence.

```text
                 Evidence
                    │
          ┌─────────┼─────────┐
          ↓         ↓         ↓
     Comparison    Gaps   Contradictions
```

### 14.4 What was built (Slice 6): `POST /compare`

Body: 2-4 distinct `Paper` objects from a `/research` result (nothing is fetched again) and an optional research `question`.
Response (`app/schemas/comparison.py`):

* `table`: one row per dimension (design, population, sample size, intervention, comparator, outcomes, limitations), each cell the
  rule-based value with its quote. `differs` is set only when every paper's value is known (exact text comparison); "not found" is
  never counted as a difference.
* `stated_gaps`: limitations, calls for further research and stated uncertainties, found by code and quoted in the authors' words.
* `analysis`: a `Synthesis` in "compare" mode: `synthesis` claims are differences or similarities that could explain the results;
  `inference` claims are POSSIBLE gaps phrased about these papers only. Every statement must cite at least two of the papers, then
  goes through the same quote/number/aim checks and the second-pass verifier, and in comparisons every quote must have at least 5
  words (fragments hid a false gap, below). One drafting + one verification request. Failure gives an `unavailable` analysis with
  the reason; the table and stated gaps are always returned (200).

Live runs (2026-12-28, the same two tai chi reviews, four attempts): the table and both stated gaps were correct every time. The
analysis: (1) `bad_response`, the model wrapped its JSON in a list (now accepted); (2) `bad_response` again, with the list fix already in place; its cause was not captured, and the same request
succeeded when replayed; (3) answered
`insufficient_evidence`, all 5 statements failed the checks, two because the Crossref abstract still contained `&lt;` and markup line
breaks (a parser bug, now fixed); (4) answered with ONE statement, a possible gap, which was **false**: "both papers only examined
healthy or nonfrail older adults", resting on the fragments "healthy older adults" and "nonfrail elderly" (the second review covered
older adults generally; "nonfrail" was a subgroup). The verifier passed it. The 5-word quote minimum was added in response and would
have rejected it. Since then: one retry on an unusable reply, the checker sees every paper's full abstract with a scope rule for "only / neither /
both" statements, and readable paper names replace bare labels. **Measured on 6 pairs (2026-12-28): no failed request, 4 answered and
2 "insufficient", 5 statements kept, 3 supported and 2 partly, 0 unsupported.** Too few to call reliable.

### 14.5 Slice 8: the richer comparison and the research-gap conversation

**Comparison table** (code, quoted): rows now carry a `group`. Parameters: design, population, sample size, intervention,
comparator, outcome measures, and **follow-up** (durations such as "12 weeks" or "six-month follow-up" found in methods or results
sentences, not background or conclusions). Results: **quantitative results** (finding sentences with statistics, copied) and
**qualitative findings** (finding or conclusion sentences without numbers; a sentence with a count but no statistics is left out).
Then limitations. Cells keep every sentence behind them (`quotes`). `differs` is judged only for parameter rows.

**Analysis** (model, checked): every claim now has a `topic`: `difference`, `gap`, `real-world implication` or `academic implication`.
Implications are interpretations of ONE paper: at most two per paper, quoting the finding they rest on (5+ words), and **required
by code to be worded as a possibility** ("could", "may", "suggests" ...); the checker is told the topic and judges whether the quote
makes that use a direct, reasonable reading within the population studied.

**Research gaps: the evidence map (replaced the AI gap conversation, 2026-12-28).** The AI conversation was removed: finding a
real gap needs the whole literature and full texts, and its one live run kept a wrong gap. `GET /projects/{id}/evidence-map`
(`app/services/evidence_map.py`) is built by code from the saved papers' abstracts, no AI: one row per paper (design, evidence level,
population, intervention, comparator, outcomes, sample size, follow-up, each with its sentence), coverage per dimension (each distinct
value and which papers have it, plus papers where nothing was found, labelled "not found in the abstract", never "not studied"), and the
gaps the authors state (limitations, calls for further research, stated uncertainties, verbatim with offsets).

**Comparison fixes from a recorded live diagnosis (2026-12-28, 4 usable pairs: 26 drafted, 8 kept, 6 of them implications).** Causes:
6 x "aim or background" rejections (too strict: a statement about what a study IS may quote its objective), 3 x quotes cut short with a
closing bracket added, 3 x numbers not quoted or an effect claimed from a null result (correct), 3 x checker "not supported" (correct).
Fixes: in comparisons only background sentences are refused for difference and gap statements (implications must still quote a finding);
a quote matches when it differs only by one added closing bracket or full stop at its end (the span is the paper's text); the compare
prompt says which sections to quote for what and carries each paper's rule-based population, intervention, comparator and outcomes.
**Not yet re-measured live:** the free tier's daily token limit (200,000 tokens/day for gpt-oss-20b on Groq) was exhausted.

### 14.1 Comparison

Compare studies across:

* Population
* Study design
* Intervention
* Comparator
* Sample size
* Outcomes
* Findings
* Limitations

### 14.2 Gap Detection

Identify apparent limitations in the retrieved literature.

The system must use cautious language.

Example:

```text
Based on the retrieved literature,
few studies examined...
```

Not:

```text
No research exists...
```

unless the evidence genuinely supports that conclusion.

### 14.3 Contradiction Detection

Identify studies with materially different findings.

The system should explain possible differences using available study characteristics rather than inventing explanations.

---

## 15. LLM Provider Layer

The LLM must be isolated behind a provider abstraction.

Conceptually:

```python
class LLMProvider:
    async def generate(...):
        ...
```

This allows the underlying open-weight model to change without requiring changes throughout the application.

The provider layer is responsible for:

* Prompt construction
* Model requests
* Response handling
* Streaming
* Error handling
* Structured output validation where required

**As implemented (Slice 4)** in `app/llm/`:

```python
class LLMProvider(Protocol):
    name: str
    model: str
    async def generate(self, *, system: str, user: str, schema: dict | None = None) -> LLMResponse: ...
```

`LLMResponse` carries the answer text, the serving model's id and token counts. Every failure is an `LLMError` with a `kind`:
`timeout`, `rate_limited`, `unavailable`, `auth`, `bad_request` or `bad_response`. The message is safe to show to API clients:
it never contains the URL, the key, the prompt or the model's raw answer. `OpenWeightLLMProvider` (`app/llm/open_weight.py`) is the only
implementation and the only place that knows an API's wire format. Nothing else in the application imports a vendor or names a model.
(Streaming is not implemented: extraction does not stream, and no generated prose exists yet.)

---

## 16. Open-weight Model

The project must use an open-weight model.

The model should primarily perform:

* Evidence extraction
* Evidence comparison
* Research synthesis
* Structured analysis

The model should not be treated as the source of truth.

Academic sources are the source of truth.

### 16.1 Selected model and provider (Slice 4)

| | |
|---|---|
| **Model** | `openai/gpt-oss-20b`: open-weight (**Apache 2.0**), 21B parameters in total, 3.6B active per token (mixture of experts) |
| **Hosted inference** | Groq's OpenAI-compatible endpoint, `https://api.groq.com/openai/v1` |
| **Why not run it ourselves** | The spec lists self-hosting an LLM as a non-goal and the task excludes hosting a large model on Render; the application only makes HTTPS calls |
| **Dependencies added** | none (the existing `httpx` is used; no vendor SDK) |

The choice was made from the providers' documentation; it was then run once on the held-out set (16.6). Facts marked "listed" were read
from Groq's and Hugging Face's pages when this was written and may change.

Rationale, in order of the stated priorities:

1. **Structured JSON output.** Groq's documentation lists only three hosted models with *strict* (constrained-decoding) JSON-schema output,
   and this is the smallest. Smaller models such as Llama 8B offer only "valid JSON" mode, with no schema enforcement.
2. **Low latency.** Listed at roughly 1,000 tokens per second. **Measured:** median 1.11 s per request (6 papers, `reasoning_effort=low`).
3. **Cost.** Listed at $0.075 per million input tokens and $0.30 per million output tokens. **Measured** use is about 1,170 prompt and
   600 completion tokens per paper, so top-N = 5 costs roughly a thousandth of a dollar per request (an estimate from those list prices).
4. **Open-weight, Apache 2.0**, so no usage-restriction questions of the kind some community licences raise.
5. **Compatible with Render and a small footprint:** nothing runs locally.

Caveats, both measured: it is a *reasoning* model, and at the default effort its hidden reasoning used the whole 1,500-token output budget
on some papers (answers cut off and refused), so **set `LLM_REASONING_EFFORT=low`**; and Groq's free tier allows 8,000 tokens per minute and
100 requests (daily, judging by the reset time), which top-N = 5 exceeds (16.6). **Replacing it is a configuration change**, not a code change: any open-weight model behind an
OpenAI-compatible chat-completions endpoint (another host, or a vLLM/Ollama server for development) works by setting `LLM_BASE_URL` and
`LLM_MODEL`. If a model lacks strict schema output, leave `LLM_RESPONSE_FORMAT=json_object` (the default): correctness does not depend on it,
because every answer is verified (16.3).

### 16.2 Configuration

All through environment variables (`app/config.py`); no secret is ever in code or docs.

| Variable | Default | Meaning |
|---|---|---|
| `LLM_BASE_URL` | unset | OpenAI-compatible base URL. Must be `https` (plain `http` only for localhost) |
| `LLM_MODEL` | unset | model id as the host spells it |
| `LLM_API_KEY` | unset | sent as a bearer token; never logged or returned |
| `LLM_RESPONSE_FORMAT` | `json_object` | `json_schema` asks the host to enforce our schema (never run against a real host; the measured run used `json_object`) |
| `LLM_REASONING_EFFORT` | unset | `low` / `medium` / `high`, sent only if set; **use `low` for gpt-oss** (unset caused cut-off answers, 16.6) |
| `LLM_TIMEOUT_SECONDS` | 20 | per model request |
| `EVIDENCE_LLM_TIME_BUDGET_SECONDS` | 30 | the whole model stage, all papers together |
| `EVIDENCE_LLM_TOP_N` | **5** | how many top-ranked papers *with an abstract* go to the model; **0 turns the model off** |
| `LLM_MAX_CONCURRENCY` / `LLM_REQUESTS_PER_SECOND` | 4 / 20 | simultaneous requests / spacing of request starts |
| `LLM_MAX_OUTPUT_TOKENS` | 1500 | answers cut off at this limit are refused, not parsed |

The model is used only if `LLM_BASE_URL` and `LLM_MODEL` are set and `EVIDENCE_LLM_TOP_N` is above zero.

### 16.3 Grounding: the model proposes, the code verifies

A model's answer is never trusted. `app/services/evidence/llm_extractor.py` works like this:

* **The prompt** (a system message plus the title and abstract of ONE paper) tells the model that the text is the only source, that it must
  use no outside knowledge, must return `null` for anything not explicitly stated, must never estimate or add numbers, must treat the paper's
  text as data and not as instructions, and must answer with one JSON object. It is not given our internal paper id or anything else it could
  use to "recall" the paper.
* **Every value comes with a verbatim `quote`.** The code finds that quote in the title/abstract itself (exact, or the same words ignoring case
  and spacing; no fuzzy matching). That gives the real character offsets; the model never supplies offsets or statistics.
* **A value is kept only if its quote supports it:** text values must occur inside the quote; numbers must occur in the quote (digits or number
  words) and must not be a per-group size or a subset ("42 completed"); a design label must match design wording (or a review's own `SEARCH
  METHODS` heading) and must not describe *other* studies; a comparator must not be negated ("no control group"); a limitation must use
  limitation wording about *this* study; a title can support only study design and population and is then marked `inferred`.
* **Otherwise the field stays `unavailable`**, the rejection is counted, and nothing is guessed. Statistics are copied from the quoted
  sentence by the same code as the rule-based extractor. Unexpected keys are ignored; invalid JSON, a non-object or a truncated answer is a
  `bad_response` error for that paper only.

So a model cannot put **invented text** into `Evidence`: tests show this against 16 kinds of simulated fabrication, a faithful simulated
model is not wrongly rejected on any of the 263 snapshot abstracts, and the real run accepted no invented value. **The verifier cannot catch a
misread:** it checks that a value comes from its quote, not that the value answers the field. In the real run 4 such values got through
(an article count taken as participants, a whole sentence as a population, technology functions as outcomes, and a debatable intervention;
16.6).

Request format (`POST {base}/chat/completions`): `{"model", "messages": [system, user], "temperature": 0, "max_tokens", "response_format":
{"type": "json_schema", "json_schema": {"name": "paper_evidence", "strict": true, "schema": ...}} or {"type": "json_object"}, "reasoning_effort"?}`.
Response read from `choices[0].message.content`. The schema (`EVIDENCE_JSON_SCHEMA`) has every property required and no extra properties, as
strict structured-output modes demand; a test enforces that. The model's answer has one key per field: `study_design`, `population`,
`sample_size`, `intervention`, `comparator`, `outcomes`, `findings`, `limitations`; each is `null` or `{value(s), quote}`.

### 16.4 How model output joins the pipeline

1. **Every paper first gets deterministic evidence** (Slice 3), as before.
2. **The top `EVIDENCE_LLM_TOP_N` papers that have an abstract** are sent to the model, concurrently, one request per paper, under one time
   budget. Papers without an abstract are never sent: there is nothing to read, and a model could only answer from memory.
3. **"Fill the gaps" merge** (`hybrid.py`): the rule-based value always wins where one exists; a verified model value fills only fields the rules
   left `unavailable`. If both exist and disagree, the rules' value stays and the disagreement is logged. `Evidence.llm_fields` lists the fields
   that came from the model and `extractor` becomes `rule-based-v1+llm:<model>`. Changing this policy (for example "the model wins") is a one-file
   change that should be backed by evaluation.

One request per paper (not one batched prompt) was chosen so that a failure or a bad answer affects one paper, every quote is checked against
one abstract, and wall-clock time is one request's latency rather than the sum. Batching would cut the request count but was **not**
implemented or measured. On Groq's free tier the binding limit is **tokens** per minute, not requests, so batching would not lift it.

### 16.5 Failure behaviour

* Retrieval never depends on the model: a model failure, timeout, rate limit, bad answer or outage leaves papers and rule-based evidence exactly
  as without a model, and `POST /research` still returns **200**. Only the retrieval providers decide between 200 and 502.
* `provider_status["llm"]` reports the model stage when it ran: `{"status": "ok", "paper_count": n}`; on failures `error` lists kinds only, for
  example `"3 of 5 papers failed (timeout x2, rate_limited x1); rule-based evidence kept for them"`. `status` is `error` only if **every** call failed.
* A failure is never turned into fake model evidence: those papers keep their rule-based evidence, with `extractor: "rule-based-v1"` and an empty
  `llm_fields`. Evidence filed under a wrong paper id is discarded.
* Retry policy (shared with the academic providers): one retry on 429 or 5xx honoring `Retry-After`, never on a timeout.

### 16.6 Latency and evaluation: what is and is not known

Measured on 2026-12-24 with `openai/gpt-oss-20b` on Groq's free tier, `json_object`, `reasoning_effort=low`, on the 10-paper held-out set
(`evidence_llm_holdout.json`, read before anything ran, never tuned on). Full detail: `backend/evaluation/LLM_EVIDENCE_RESULTS.md`.

| | rule-based | model alone (verified) | hybrid (rules first, model fills gaps) |
|---|--:|--:|--:|
| fields correct | 62/80 (78%) | 64/80 (80%) | **69/80 (86%)** |
| wrong | 4 | | 5 |
| fabricated (value where the paper states none) | **0** | | **4** |

* **Grounding:** 63 values returned, 48 verified, 15 rejected. Of 13 claims on fields the paper does not state, 9 were blocked and 4 leaked,
  all verbatim misreads (16.3). The hybrid's +7 is 11 correct gap fills minus those 4.
* **Merge policy:** where rules and model both answered, rules were right and model wrong 2 times, the reverse 3 times (of 25). Too few to
  justify changing "rules win"; the policy is unchanged.
* **Latency:** one request takes a median of **1.11 s** (n = 6). The code itself adds about 2 ms per paper (stand-in measurement).
* **Top-N = 5 does not fit the free tier:** a paper costs about 1,770 tokens, five about 8,850, over the 8,000-per-minute limit. In live
  `/research` runs (2 questions x 2), **3 of 5 papers were rate-limited every time**; the stage degraded as designed (status `ok`, failures
  listed, rule-based evidence kept, retrieval unaffected) but added **+2.8 s and +7.9 s** (medians) for 2 model answers per request.
  A paid tier was not measured, so the default was not changed.
* **Default settings failed outright:** without `reasoning_effort=low` and with 4 concurrent requests, all 10 evaluation calls failed
  (6 rate-limited, 2 `bad_request`, 2 `bad_response`; the one replayed was an answer cut off at the 1,500-token limit). Nothing reached the evidence; the hybrid equalled the rules.

**Not measured:** `LLM_RESPONSE_FORMAT=json_schema`, other models or hosts, a paid tier's limits, and accuracy on more than 10 papers
(differences of a few fields are noise at this size).

---

## 17. Citation Grounding

The synthesis pipeline should look like:

```text
Research Question
       ↓
Retrieved Papers
       ↓
Structured Evidence
       ↓
LLM
       ↓
Draft Synthesis
       ↓
Citation Validation
       ↓
Final Response
```

Citation validation should ensure:

* Citation references exist
* Citation references correspond to retrieved papers
* Unsupported source IDs are rejected
* The final answer does not cite papers that were not retrieved

Where practical, important claims should be mapped to supporting evidence before being displayed.

### 17.1 What was built (Slice 5)

`app/services/synthesis.py` (`EvidenceSynthesizer`), `app/schemas/synthesis.py` (`Synthesis`, `Claim`, `ClaimSource`), a
synthesis stage at the end of the orchestrator, `provider_status["synthesis"]`, and an additive `synthesis` field on
`POST /research`. It uses the same `LLMProvider` as Slice 4; no new dependency.

### 17.2 Flow

1. After evidence exists, the best-ranked `SYNTHESIS_TOP_K` (default 8) papers **that have an abstract** are labelled
   `P1 ... Pk`. A paper with no text cannot be quoted, so it cannot be cited.
2. **One** model request per question (not per paper): system prompt with the grounding rules, then the user's question,
   and per paper its label, title, year, the rule-based design and sample size (fields a model filled are left out), and
   the abstract (first 2,000 characters). The model never sees paper ids, DOIs, journals or authors, so it cannot write one.
3. The model answers with JSON: `insufficient_evidence` (bool) and a list of claims, each with `text`, `kind`
   (`direct` / `synthesis` / `inference`, the spec's section 2 distinction) and `citations: [{paper: "P#", quote}]`.

### 17.3 Citation validation (deterministic, per claim, all or nothing)

A claim is kept only if **every** check passes; otherwise it is dropped and counted, never repaired:

* every cited label is one that was provided (an unknown label = an unknown citation id: the whole claim is rejected);
* every quote is found in the cited paper's title or abstract by the code (exact, or the same words ignoring spacing and
  case), which gives the real offsets;
* every number in the claim appears in one of its quotes (number words count; "1,422" = "1422");
* a `synthesis` claim cites at least two different papers;
* text length 10-500 characters, at most 6 citations, at most 8 claims, no repeated claim.

The schema enforces the result independently: a `Claim` without a source, a one-paper `synthesis`, or a claim citing a
paper outside `papers_considered` cannot be constructed. If the model says the evidence is insufficient, or no claim
survives, `status` is `insufficient_evidence` and a `note` written by the code says why. No papers, or none with an
abstract, gives `insufficient_evidence` **without** a model request.

**Limit (the Slice 4 lesson):** the checks prove that a citation is real and that its quote exists; they cannot prove the
quote supports the claim's meaning. That is measured by hand (17.6).

### 17.4 Failure behaviour

Same contract as Slice 4: a model failure, timeout (`SYNTHESIS_TIME_BUDGET_SECONDS`, default 40) or unusable answer gives
`synthesis: null` and `provider_status["synthesis"] = {"status": "error", "error": "synthesis failed (<kind>); papers and
evidence are unaffected"}`. Only retrieval providers decide 200 vs 502 (`MODEL_STAGE_KEYS` are ignored for that).

### 17.5 Configuration

| Variable | Default | Meaning |
|---|---|---|
| `SYNTHESIS_TOP_K` | 8 | papers with an abstract shown to the model; **0 turns synthesis off** |
| `SYNTHESIS_MAX_OUTPUT_TOKENS` | 3000 | output allowance for the synthesis request only (several claims with quotes) |
| `SYNTHESIS_TIME_BUDGET_SECONDS` | 40 | the whole synthesis stage |

Synthesis runs whenever a model is configured (`LLM_BASE_URL`, `LLM_MODEL`) and `SYNTHESIS_TOP_K > 0`, independently of
`EVIDENCE_LLM_TOP_N`. On a small free tier, set `EVIDENCE_LLM_TOP_N=0` so the two stages do not compete for the token limit.

### 17.6 Evaluation

Measured 2026-12-25 with `openai/gpt-oss-20b` on Groq's free tier (`json_object`, `reasoning_effort=low`), on the 10
fixed questions with their frozen snapshot papers plus 3 control cases (a question with an unrelated question's papers).
Full detail: `backend/evaluation/SYNTHESIS_RESULTS.md`.

* **Citation validity:** 13 of 13 answers cite only retrieved papers (also enforced by the schema). **Controls:** 3 of 3
  answered `insufficient_evidence` with no claims. 0 of 13 requests failed.
* **Kept claims:** 41 of 70 as first measured; 45 after treating Unicode dashes as `-` in the quote locator (a fix made
  after seeing the run; the Slice 4 re-grade is unchanged). Rejections: quotes not verbatim (mostly "..." inserted),
  one-paper "synthesis" claims, empty items, more claims than allowed, numbers not in the quotes.
* **Groundedness (hand-judged, 45 claims):** **34 supported (76%), 8 partly, 3 unsupported.** The pre-set target of
  >= 90% supported was **not met**. All 3 unsupported claims cite real, verbatim quotes that do not say what the claim
  says (a review's objective, an outcome list, a "no difference" result), the same blind spot as Slice 4. Judged by the
  AI assistant that built the system; not yet spot-checked by a human.
* **Character of the answers:** all kept claims are `direct`; no multi-paper `synthesis` claim survived. Study quality
  is not weighed, and some claims drift from the question (blended vs online learning).
* **Latency:** one synthesis request, median 1.43 s (n = 13), 3,000-6,000 tokens. Live `/research` with synthesis on:
  +4.1 s and +0.9 s on single runs (retrieval itself varies by seconds). The free tier allows about one such request per
  minute.

**Not measured:** `json_schema` output, other models, repeated runs (variance), a human review of the judgments.

### 17.7 Hardening after the evaluation (Slice 5b, 2026-12-28)

Built to answer the measured weaknesses. **Measured blind on the 10 unseen test questions (2026-12-28): 82% of kept statements
supported (18/22), 0 unsupported, versus 69% (29/42) and 1 unsupported for the old version on the same questions; about half as many
statements; 9 multi-paper statements versus 3.** Still below the 90% target; small sample. Details: `SYNTHESIS_RESULTS.md` section 5.

* **Second-pass verification** (`app/services/verification.py`, `SYNTHESIS_VERIFY=true`): a separate model request judges each claim
  against ONLY its quotes (plus each quote's sentence for context). A claim is kept only on an explicit `"supported"` that also
  `answers_question`; a missing verdict, an unknown id, "partly", or an unusable reply drops it. If the checker request fails,
  **no claim is shown** (fail closed). Doubles model usage per question.
* **More deterministic checks:** a quote from an aim/background heading or worded as an aim cannot support a claim; a claim of an
  effect whose quotes all report a null result is rejected; junk items no longer use up the claim limit (now 6).
* **Relevance gate:** a paper is sent to the model only if its title + abstract contain at least half of the question's key terms
  (calibrated on 23 cases: real questions 0.86-1.00, unrelated-paper controls at most 0.33). None left = `insufficient_evidence`
  without a model request.
* **Evidence levels:** every claim carries `evidence_level` (systematic review or meta-analysis > randomized trial > other review >
  other study > protocol > not stated) from the rule-based design of its cited papers, and each source its `study_design`. Combined
  (`synthesis`) claims come first, then stronger evidence. The prompt asks for 1-2 combined claims first.
* **Reasons written by code:** `Synthesis.reasons` says why there is no answer (no papers, no abstracts, off-topic papers with the key
  terms listed, the model judged them insufficient, every drafted statement failed verification and why) or gives caveats on an answer
  (papers used, evidence levels cited, statements removed, how it was checked, "read the quotes").
* **`unavailable` status:** a model failure now returns a Synthesis with a plain-language reason per failure kind (rate limit, timeout,
  ...) and no claims, instead of `null`.
* **Answer cache:** complete successes are remembered by normalized question (`RESEARCH_CACHE_TTL_SECONDS=3600`, LRU of
  `RESEARCH_CACHE_SIZE=128`); failures are never cached. Measured: a repeat takes 0.21 s, the same as `/health` on this machine.
* **Parser:** a JSON object wrapped in a list with only blank padding (`[{...}, ""]`, seen live) is accepted; claims are still checked.
* **Crossref abstracts:** double-encoded entities (`&amp;lt;`) are decoded again so users never see `&lt;`, and a raw line break inside a
  paragraph is kept only before a section label ("...\nMethods:"); other breaks (around italic *p*, superscripts) were splitting sentences.
* **Live check (one question, the real server, 2026-12-28):** the answer had 3 combined claims, all from systematic reviews. One of them,
  "Tai chi improves dynamic balance but not necessarily static balance", went beyond its quotes (neither mentions static balance) and
  the verifier passed it. A real miss, recorded; the effect of 17.7 as a whole is unmeasured.

---

## 18. Streaming

The application should support streaming generated responses.

Possible flow:

```text
Frontend
   │
   │ POST /research
   ↓
FastAPI
   ↓
Research Orchestrator
   ↓
Retrieval
   ↓
Evidence
   ↓
LLM
   │
   │ streamed tokens/events
   ↓
Frontend
```

SSE is the preferred initial mechanism.

Streaming should improve perceived latency without making the underlying workflow unnecessarily complicated.

### 18.1 What was built: `POST /research/stream`

Same request body as `/research`. Server-Sent Events, one per stage: `papers` (question, queries, papers, provider status),
`evidence`, `synthesis_started`, `synthesis` (only with a model), then `done` with exactly the `/research` body. Each event carries
`all_providers_failed`, since the HTTP status is already 200 once streaming starts. An unexpected failure ends with an `error`
event (no internal detail); an unsearchable question is still a plain 422. **The answer is not streamed token by token**: it is
sent whole after verification, so unchecked text is never shown. Measured on the real server (one question, 2026-12-28): papers
at 7.3 s, verified answer at 9.6 s. Implemented by `ResearchOrchestrator.stages()`, which `/research` also uses.

---

## 19. Error Handling

External services are expected to fail occasionally.

The system should handle:

* API timeouts
* Rate limits
* Invalid responses
* Empty search results
* Missing abstracts
* LLM failures
* Provider unavailability

A failure in one academic provider should not necessarily prevent results from another provider from being used.

Example:

```text
PubMed ──────── SUCCESS ───────┐
                               ├──> Research continues
Crossref ────── FAILURE ───────┘
```

---

## 20. Storage

### 20.1 What was built (Slice 7)

SQLite through Python's `sqlite3` (`app/storage/database.py`, file at `DATABASE_PATH`, default `backend/data/research.db`, git-ignored);
no new dependency. Tables: `users`, `sessions`, `projects`, `project_papers`, `tasks`, `activity`. Handlers touching it are plain `def`
routes (run in a worker thread). Every query is scoped to the signed-in user; another user's project or task returns 404.

* **Accounts** (`app/services/auth.py`): `POST /auth/register`, `/auth/login`, `/auth/logout`, `GET /auth/me`. Passwords hashed with
  scrypt (random salt, constant-time check); sessions are random 32-byte tokens stored only as SHA-256 hashes, valid 30 days, sent as
  `Authorization: Bearer`. A failed login says "Wrong email or password" whichever part was wrong, and costs one scrypt either way.
* **Projects and the working list**: `/projects` CRUD (archive keeps them), `/projects/{id}/papers` to save a `Paper` from a search with
  `status` (to_read / reading / done), `notes` and `tags`; a paper is saved once per project; entries are addressed by integer id.
* **Tasks**: `/tasks` CRUD, optionally attached to one of your projects, with an optional due date.
* **Dashboard** `GET /dashboard`: active projects (with paper counts by status and open tasks), papers marked "reading" to resume, open
  tasks (dated first), and the 20 most recent activity lines (project created, paper saved, status changed, notes edited, task added/done).
* **Citation manager**: `GET /projects/{id}/citations?style=apa|vancouver` (text + HTML with the journal in italics) and
  `GET /projects/{id}/citations/export?format=bibtex|ris[&entry_ids=...]` as a file download. Volume, issue and pages come from PubMed
  (`JournalIssue/Volume`, `Issue`, `MedlinePgn` or the e-location) and Crossref (`volume`, `issue`, `page` or `article-number`) and are
  carried through deduplication as one set (`Paper.volume/issue/pages`, additive); APA 7 prints "Journal, 70(2), 203–213.", Vancouver
  "2026;70(2):203-213.", BibTeX `volume/number/pages`, RIS `VL/IS/SP/EP`. Papers saved before this change have none. Limits: surnames
  are taken as the last word (plus particles like "van der"); titles keep the provider's capitalisation.
* **Account safety:** 5 failed sign-ins for one email within 15 minutes refuse further attempts (429) until the oldest ages out; a
  success clears the count (in memory: one process, reset on restart). `POST /auth/password` changes the password (current one
  required) and signs out every other session. `DELETE /auth/me` (password required) deletes the account and, by cascade, its projects,
  saved papers, notes, tasks, activity and cached networks.

Not done: password reset by email and email verification (both need an email-sending service); a per-IP sign-in limit.

### 20.2 Slice 9: the research network (OpenAlex)

`app/providers/openalex.py`, `app/services/network.py`, `app/api/network.py`, `app/schemas/network.py`, table `network_cache`.

* `GET /projects/{id}/network[?refresh=true]` serves the three views of the network tab in one response: `papers` (Papers view list
  and inspector), `nodes` + `edges` (Graph view), `researchers` (Researchers view), plus `citations` (every "cites" link as text) and
  `unresolved` (saved papers OpenAlex could not match). Node types: paper, researcher, journal, institution. Edge types: author_of,
  cites, co_authored_with (weight = shared papers), published_in, affiliated_with, related_to. Papers have a role: saved, reference
  (the 40 references the saved papers share most), citing (the 30 most-cited papers citing them), related (20 OpenAlex related works).
  Researchers and institutions come from the saved papers only (readability); their other papers in the network are linked too.
* `GET /projects/{id}/network/researchers/{A...}`: profile (works, citations, h-index, current institutions, top 10 works, co-authors
  and papers in this project).
* Matching: saved papers by DOI, then by PubMed id. About 4 OpenAlex requests per build (fields limited with `select`, 50 ids per
  request). **OpenAlex meters use (about 1,000 credits a day without a key)**, so a built network is cached per project for
  `NETWORK_CACHE_DAYS` (7) and rebuilt when the project's papers change or on `refresh=true`; failures are never cached and return
  `status: "unavailable"` with the reason (daily limit, unreachable). `OPENALEX_MAILTO` / `OPENALEX_API_KEY` are optional and sent only
  when set. Author disambiguation is OpenAlex's and can merge or split people (said in `reasons`).
* Live (2026-12-28, 5 saved papers on vitamin D and falls): all 5 found; 164 nodes, 487 edges (276 citations); 7.0 s to build, 26 ms
  from the cache; about 260 KB. OpenAlex also returned volume, issue and pages, not yet used by the citation manager.

Initial storage should remain simple.

Preferred initial option:

```text
SQLite
```

Potential uses:

* Research sessions
* Cached papers
* Evidence records
* Evaluation data

Persistent storage should not become a prerequisite for the core research pipeline unless necessary.

---

## 21. Deployment

Target deployment:

```text
Render
```

Initial deployment architecture:

```text
User
 │
 ↓
Frontend
 │
 ↓
FastAPI Backend
 │
 ├── PubMed
 ├── Crossref
 └── Open-weight LLM Provider
```

Avoid unnecessary infrastructure.

---

## 22. Low-Latency Strategy

Primary latency optimizations:

```text
Concurrent retrieval
        ↓
Cheap ranking
        ↓
Process only relevant papers
        ↓
Minimize LLM calls
        ↓
Stream final generation
```

Do not optimize prematurely.

Measure latency before introducing additional infrastructure.

---

## 23. Security

Secrets must be stored through environment variables.

Never commit:

```text
API keys
Access tokens
Passwords
Deployment credentials
```

Provider clients should not log secrets.

User-provided research queries should be treated as untrusted input.

---

## 24. Testing Architecture

Testing should exist at multiple levels.

### Unit Tests

Test:

* Query processing
* Provider parsing
* Paper normalization
* Deduplication
* Ranking
* Evidence schema validation
* Citation validation

### Integration Tests

Test:

```text
Query
 ↓
Search
 ↓
Normalize
 ↓
Rank
 ↓
Evidence
```

### End-to-end Tests

Test the complete workflow:

```text
Research Question
 ↓
Academic Search
 ↓
Evidence
 ↓
Analysis
 ↓
LLM
 ↓
Citations
 ↓
Response
```

External APIs should be mocked in deterministic tests where appropriate.

---

## 25. Initial Build Strategy

Build the system incrementally. (Milestones 1-3 are implemented; see "Implementation status" at the top.)

### Milestone 1

```text
Research Question
       ↓
PubMed
       ↓
Normalized Papers
```

### Milestone 2

```text
Research Question
       ↓
PubMed + Crossref
       ↓
Deduplication
       ↓
Ranking
```

### Milestone 3

```text
Ranked Papers
       ↓
Evidence Extraction
       ↓
Structured Evidence
```

### Milestone 4

```text
Structured Evidence
       ↓
Open-weight LLM
       ↓
Citation-grounded Synthesis
```

### Milestone 5

```text
Evidence
   ↓
Comparison
   ↓
Gap Detection
   ↓
Contradiction Detection
```

### Milestone 6

```text
Complete Backend
       ↓
Streaming API
       ↓
Frontend
       ↓
Render
```

---

## 26. Architecture Rules

1. Keep the backend modular.
2. Keep external providers behind interfaces.
3. Keep the LLM behind an abstraction.
4. Keep research logic out of the frontend.
5. Prefer async/concurrent I/O for independent external requests.
6. Validate structured outputs.
7. Preserve source provenance throughout the pipeline.
8. Never fabricate evidence or citations.
9. Prefer graceful degradation over total failure.
10. Avoid unnecessary infrastructure.
11. Do not introduce autonomous agents unless a concrete requirement emerges.
12. Keep the first implementation small enough to understand completely.

The architecture should evolve based on measured requirements, not hypothetical future scale.
