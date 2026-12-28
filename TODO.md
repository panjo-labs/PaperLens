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
      **Evaluated live once** (2026-12-24, `gpt-oss-20b` on Groq free tier, 10 held-out papers): hybrid 69/80 (86%) vs rules 62/80 (78%),
      but 4 fabricated values vs 0. See `backend/evaluation/LLM_EVIDENCE_RESULTS.md`.
- [x] **Slice 5 (code and tests)** - cited synthesis: one model request per question over the top-k papers with an abstract,
      claims citing papers by label with verbatim quotes, deterministic citation validation (unknown label, non-verbatim quote, number
      not in quotes, one-paper "synthesis" -> claim dropped), `insufficient_evidence` fallback, `synthesis` field, `provider_status["synthesis"]`,
      evaluation harness with 3 control cases. **Evaluated live once** (2026-12-25): citation validity 13/13, controls 3/3,
      groundedness 34/45 supported (76%, target 90% not met), 3 unsupported. See `backend/evaluation/SYNTHESIS_RESULTS.md`.

## Next

- [x] **Measured Slice 5b blind** (2026-12-28): 82% supported (18/22), 0 unsupported, vs 69% (29/42), 1 unsupported before. Below the
      90% target; small sample. `SYNTHESIS_RESULTS.md` section 5.
- [x] **Evaluated /compare on 6 pairs**: 3 supported, 2 partly, 0 unsupported of 5 kept; 2 pairs "insufficient".
- [ ] **Groundedness is still below target.** Remaining errors are overstatements: causal wording for associations, a dropped condition
      or hedge, "both papers ..." when one quote shows it. Candidates (unmeasured): a code check that flags causal verbs when every quote
      only says "associated/link/relationship"; asking the checker to compare hedges explicitly. Any change must be measured on NEW
      questions (the test set has now been judged).
- [x] Research-gap AI conversation **removed** (user decision, 2026-12-28) and replaced by the code-built evidence map (`/projects/{id}/evidence-map`).
- [ ] **Re-measure the comparison fixes live** on the 6 recorded pairs (`run_synthesis_eval.py --set compare --pause 90`) once Groq's daily
      token limit (200,000/day on the free tier) allows; then judge the kept statements.
- [ ] **Free-tier capacity:** one comparison is about 8-9k tokens (draft + checker with full abstracts), at the edge of 8,000 tokens/minute,
      and 200,000 tokens/day caps a day's use. Options: a paid tier, or another model (limits are per model).
- [ ] **A human should spot-check** `synthesis_blind_test.json` (63 statements) and `comparison_judgments.json` before the numbers are quoted.
- [ ] **Recommended `backend/.env` for the free tier:** `LLM_REASONING_EFFORT=low` (without it answers get cut off), `EVIDENCE_LLM_TOP_N=0`
      (leaves the token budget to synthesis + verification), `CORS_ORIGINS=http://localhost:3000` for a local frontend.
- [x] **Slice 7** (2026-12-28): accounts, projects + working list (status, notes, tags), tasks, recent activity, dashboard, citation
      manager (APA 7, Vancouver, BibTeX, RIS). 51 tests.
- [x] **Slice 8** (2026-12-28): richer comparison table (follow-up, quantitative and qualitative results, possible implications) and the
      research-gap conversation (`/research-gap`). One live run each; the gap run kept one wrong point (see ARCHITECTURE 14.5).
- [x] **Slice 9** (2026-12-28): research network from OpenAlex (`/projects/{id}/network`, researcher profiles), cached per project.
- [ ] **Frontend** (user's spec): research network tab per project with three views sharing one detail panel: Papers (list + inspector, Linear-like), Graph
      (interactive citation network: papers, researchers, journals, institutions; author of, cites, co-authored with, published in,
      affiliated with, related to), Researchers (profiles, publications, co-authors, ResearchRabbit-like), data from OpenAlex.
- [x] Accounts: failed-login limit, change password, delete account (2026-12-28).
- [ ] Accounts: password reset by email and email verification need an email-sending service (not chosen); per-IP sign-in limit.
- [x] Citation manager: volume, issue and pages from PubMed and Crossref (2026-12-28). Papers saved earlier lack them.
- [ ] Network: OpenAlex credits (about 1,000/day without a key) limit how many projects can be built per day; consider a key for deployment.

- [x] **Run the Slice 4 model evaluation** (done 2026-12-24; results in `backend/evaluation/LLM_EVIDENCE_RESULTS.md`, `ARCHITECTURE.md` 16.6).
- [ ] **Decide whether the model may add values at all, given 4 fabricated values in 10 papers** (verbatim misreads the verifier accepts;
      rules alone fabricated none). Options: keep it opt-in as now; restrict it to fields where misreads were not seen; or add semantic checks
      (participants quote must name people, population must not be a whole sentence, no outcomes for scoping reviews). Any verifier change must
      be measured on a **new** gold set: `evidence_llm_holdout.json` has now been seen.
- [ ] **Have a human spot-check `backend/evaluation/synthesis_judgments.json`** (at least the 11 partly/unsupported claims and a
      sample of the supported ones) before quoting the 76% figure: the judge was the assistant that built the system.
- [ ] **Decide how to raise synthesis groundedness** (measured 76% supported, 3 of 45 unsupported). Candidates, none measured:
      reject quotes that are a paper's objective/aim sentence; require a claim's key terms to occur in its quotes; show the model
      each paper's rule-based design so it can weigh evidence; ask for fewer claims. Measure any change on NEW questions, since
      the 10 snapshot questions have now been seen.
- [ ] Study comparison, contradiction detection, research-gap detection (spec section 4.8 / 5), on top of `Evidence`
- [ ] SSE streaming of the generated answer; React/Next.js frontend; Render deployment
- [ ] Final evaluation across the whole pipeline (spec section 12): time to first streamed token, groundedness, citation correctness

## Known issues and decisions to revisit

### Language model (Slice 4)
- [ ] Accuracy was measured on only 10 papers (differences of a few fields are noise); one model, one host, `json_object` only.
      `LLM_RESPONSE_FORMAT=json_schema` has never been exercised against a real host.
- [x] `LLM_REASONING_EFFORT=low` is accepted by Groq and **required** for gpt-oss: without it answers were cut off at 1,500 tokens.
      Median latency at `low`: 1.11 s per request. Effect of `medium`/`high` on quality was not measured.
- [ ] **Top-N = 5 exceeds Groq's free tier** (8,000 tokens/minute; a paper costs about 1,770 tokens): 3 of 5 papers were rate-limited on every live
      `/research` run, adding 3 to 8 s for 2 model answers. The default was not changed because a paid tier was not measured. Batching would not
      help: the limit is on tokens, not requests. Also 100 requests per day, so the free tier cannot serve real traffic.
- [ ] The evaluation runner's per-paper latency includes time spent waiting in the rate limiter (it read 30 s in a throttled run); time only the
      HTTP call if that number is to be quoted.
- [ ] The verifier rejected 15 of 63 model values in the real run (reasons in the report); the rejected ones were not individually audited, so
      how many were honest answers rejected for loose phrasing is unknown.
- [ ] Single-digit number words ("five trials") and values spread over several sentences are still missed by the rules; the model may fill them.
- [ ] The model stage adds one request per top-N paper at the end of `/research`; its latency is on the critical path (concurrent, but still after retrieval).

### Cited synthesis (Slice 5)
- [ ] No multi-paper `synthesis` claim survived the live run: the model labels single-paper conclusions as "synthesis" (rejected) and
      multi-paper claims as "direct". The answer is effectively a list of per-paper findings. Whether to relabel instead of reject
      was not decided (rejecting is the conservative choice).
- [ ] Study quality is not weighed: a 13-person uncontrolled study and a meta-analysis read the same. Relevance drift (blended vs
      online learning) also seen.
- [ ] The model sometimes returns more claims than allowed (13 and 15) and inserts "..." into quotes despite the prompt.
- [ ] Only one run of one model; no variance measured; `json_schema` never exercised. Live `/research` latency measured on single runs.
- [ ] On Groq's free tier (8,000 tokens/minute) one synthesis request (3,000-6,000 tokens) allows about one `/research` per minute;
      extraction (`EVIDENCE_LLM_TOP_N`) must be 0 to leave room for it.
- [ ] SSE streaming (spec 7, 18) not implemented: the answer arrives with the whole response.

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

### Fixed during Slice 5
- [x] The quote locator (`llm_extractor._locate`, shared by both model stages) rejected quotes that differed only in dash characters
      (the model writes U+2011 non-breaking hyphens). Dashes are now treated as `-`; offsets still point at the paper's own text.
      Found from the live synthesis run, so the post-fix synthesis numbers are reported separately; the Slice 4 re-grade is unchanged.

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
