# TODO

Design lives in `ARCHITECTURE.md`; requirements in `PROJECT_SPEC.md`; measured results in `backend/evaluation/`.

## Done

- [x] **Slice 1** - question -> query normalization -> PubMed (`esearch` + `efetch`) -> normalized `Paper[]`
- [x] **Slice 2A** - Crossref provider; both providers searched concurrently; one provider failing never discards the other's papers
- [x] **Slice 2B** - deduplication (DOI -> PMID -> exact title) and lexical ranking; offline retrieval evaluation
- [x] **Provider rank preserved** - `Paper.provider_ranks`, kept through combine -> dedup -> rank (not used for ordering yet)
- [x] **Slice 3** - structured evidence extraction: strict `Evidence` schema, `EvidenceExtractor` interface, deterministic
      rule-based extractor, `evidence` collection on `POST /research`, hand-checked evaluation (dev + holdout)
- [x] **Slice 4 (code and tests)** - open-weight model integration for evidence extraction: `LLMProvider` abstraction and
      `OpenWeightLLMProvider` (OpenAI-compatible, vendor-agnostic), quote-verified `LLMEvidenceExtractor`, "fill the gaps" hybrid merge,
      `EVIDENCE_LLM_TOP_N` limit, graceful failure with `provider_status["llm"]`, model-vs-rules evaluation harness, live smoke script.
      **The model has not been run** (no credentials were available): see the first item under "Next".

## Next

- [ ] **Run the Slice 4 model evaluation (blocks any claim about the model).** Put `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` in `backend/.env`
      (recommended first choice: `openai/gpt-oss-20b` on Groq, see `ARCHITECTURE.md` 16.1), then from `backend/`:
      `python evaluation/run_llm_evidence_eval.py --write` and `python evaluation/live_smoke_llm.py`. Record the model's accuracy, its
      hallucination/verification numbers, per-paper latency and `/research` latency, and decide from them: the merge policy ("fill the gaps"
      vs "model wins"), the default `EVIDENCE_LLM_TOP_N` (5 is a guess), whether to batch papers into one prompt, and `LLM_REASONING_EFFORT`.
- [ ] **Slice 5** - cited synthesis written by the model, citation validation (cite only retrieved papers; reject unknown ids)
- [ ] Study comparison, contradiction detection, research-gap detection (spec section 4.8 / 5), on top of `Evidence`
- [ ] SSE streaming of the generated answer; React/Next.js frontend; Render deployment
- [ ] Final evaluation across the whole pipeline (spec section 12): time to first streamed token, groundedness, citation correctness

## Known issues and decisions to revisit

### Language model (Slice 4)
- [ ] **Accuracy, hallucination rate and latency of the model are unmeasured** (`evaluation/LLM_EVIDENCE_RESULTS.md` states this). Do not quote any
      model number until the run above is done; the held-out set is only 10 papers, so differences of a few points are noise.
- [ ] The model recommendation comes from provider documentation read on the day it was written, not from testing. Verify the model id, strict
      schema support, limits and prices before relying on them; `LLM_RESPONSE_FORMAT=json_schema` has never been exercised against a real host.
- [ ] `gpt-oss-20b` is a reasoning model: check whether `LLM_REASONING_EFFORT=low` is accepted by the host and how it changes latency and quality.
- [ ] Hosted free tiers rate-limit; if requests-per-minute binds, consider batching several papers per prompt (not implemented, not measured).
- [ ] The verifier is deliberately strict (a quote must exist verbatim; a value must sit inside its quote). That protects against fabrication but
      may reject honest answers a real model phrases loosely; the rejection reasons in the run report show how often.
- [ ] Single-digit number words ("five trials") and values spread over several sentences are still missed by the rules; the model may fill them.
- [ ] The model stage adds one request per top-N paper at the end of `/research`; its latency is on the critical path (concurrent, but still after retrieval).

### Verification and deployment
- [ ] **Python 3.11 is untested.** `pyproject.toml` requires `>=3.11` but only 3.10 has been available locally, so every test run so far
      was on 3.10. Install 3.11+ and run the suite before relying on the pin.
- [ ] No deployment config exists (`render.yaml` / `.python-version`). Add when preparing Render; keep it consistent with `pyproject.toml`.
- [ ] Timing-based tests have only run on Windows (coarse timers); run them on Linux before trusting the margins.

### Ranking (`app/services/ranker.py`)
- [ ] On the 10-question evaluation the lexical ranker performs about the same as keeping PubMed's own order
      (recall@10 0.48 vs 0.43; recall@20 0.64 vs 0.74). Treat it as a baseline.
- [ ] Ideas, to be tried only against a larger judged set with some questions held out: down-weight generic words
      ("effect", "improve"), fuse our score with `provider_ranks` (reciprocal rank fusion).
- [ ] Judged data is one reviewer's reading and skewed toward PubMed (59 of 80 relevant papers); have a second person review `judgments.json`.

### Deduplication
- [ ] Two records of one paper with *different* DOIs are not merged (seen: a journal that re-registered its DOIs). A title match never
      overrides conflicting DOIs because Cochrane review versions share titles; a safe rule for the exception is still open.

### Evidence extraction (`app/services/evidence/`)
- [ ] **Honest accuracy is about 73% of fields on unseen papers** (47/64 on the holdout before any fix to it; see `EVIDENCE_RESULTS.md`).
      Later numbers in that file were measured on papers the rules were tuned on and are optimistic. Create a **fresh unseen set** before quoting a new figure.
- [ ] Weakest fields: `outcomes`, `comparator`, `intervention` (abstracts often name them indirectly or via abbreviations).
- [ ] Single-digit number words ("five trials") are not read; larger number words are.
- [ ] Design label from the abstract alone can be less specific than the truth (a title may say "meta-analysis" when the abstract never does).
- [ ] About a third of papers have **no abstract** (126 of 389 unique snapshot papers, 58 of 152 in a live run), so their evidence is mostly
      `unavailable`. Crossref rarely supplies abstracts; consider fetching missing abstracts from PubMed by DOI.
- [ ] **Response size:** evidence is about 55-60% of the `/research` response (80-120 KB for ~40 papers). Consider an opt-in flag or a top-N limit.
- [ ] **Latency:** rule-based extraction adds roughly 100-150 ms per request (about 3-5 ms per paper) and runs on the event loop, blocking other requests
      for that time. Fine for now; move to a worker thread or limit to the top-N papers if concurrent load makes it matter.
- [ ] `limitations` is rarely available (about 10% of abstracts); abstracts seldom state study limitations.

### Fixed during Slice 4 (recorded so the history is honest)
- [x] The rule extractor read "a total of 1,422 articles" as **422** studies (a number restarted after its thousands separator). A
      wrong value with a valid-looking citation: the old traceability audit could not see it. Fixed and tested.
- [x] The sentence splitter did not split where a full stop has no following space ("criteria.For acute...", seen in a real Cochrane abstract).
- [x] The design inferred from a review's `SEARCH METHODS` heading cited an arbitrary sentence; it now cites the heading's sentence.
- [x] The default model request spacing (5 per second) added about 0.9 s to `/research`; it is now 20 per second.
Measured Slice 3 results on the 18 earlier gold papers are unchanged by these fixes.

### Repository hygiene
- [ ] Add a `.gitattributes` to settle line endings (git warns LF -> CRLF on Windows).
- [ ] `backend/evaluation/pools.json` is about 800 KB; decide whether snapshots belong in the repo.
- [ ] Starlette's `TestClient` warns it will require `httpx2` in future.

### Query processing
- [ ] Quotes, brackets and field tags are stripped, so users cannot supply PubMed phrase/field syntax; lowercase `or`/`not` stay as literal words.
