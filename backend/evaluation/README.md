# Retrieval evaluation (Slice 2B baseline)

A small, deterministic way to check whether **deduplication + ranking** put useful papers near
the top. It is deliberately lightweight: a baseline we can improve against, not a benchmark.

## Files

| File | What it is |
|---|---|
| `questions.json` | 10 fixed research questions (8 health/physiotherapy, 1 psychology/sleep, 1 education) |
| `pools.json` | **Snapshot** of what real PubMed and Crossref returned for each question on the recorded date (20 papers each). Makes the evaluation offline and repeatable. |
| `judgments.json` | The papers judged relevant (6-10 per question), copied from `pools.json` with their titles |
| `run_eval.py` | Offline runner: `python evaluation/run_eval.py [--verbose] [--write]` |
| `build_pools.py` | One-off script that re-creates `pools.json` from the live APIs (only when you want to refresh the data) |
| `RESULTS.md` | Latest table, written by `run_eval.py --write` |

## How the relevance judgments were made

1. Snapshot first (`build_pools.py`), then judge, then run the ranker, in that order.
2. For each question the deduplicated pool was read **in provider order (unranked)**: title plus the start of the
   abstract. The ranker output was not looked at while judging.
3. **Relevant** = the paper directly studies the question's intervention/exposure in the question's population
   or topic *and* reports results (primary study, systematic review/meta-analysis, evidence summary).
   Protocols, editorials, measurement/mechanism papers and other conditions were left out.
4. Only papers that were actually retrieved are listed. `tests/test_evaluation_dataset.py` fails if a judged id
   is missing from the snapshot or its title does not match.

## Metrics

* **recall@k**: share of the judged-relevant papers that appear in the top k results.
* **MRR**: 1 / rank of the first relevant paper (1.0 means a relevant paper is first).
* Compared against a **baseline**: deduplicated results in provider order (PubMed's 20, then Crossref's 20), which is
  what the API returned before ranking existed.

## Limits (read before trusting the numbers)

* **One reviewer's judgments.** They were made by an AI assistant reading titles/abstracts and have not been
  independently checked. Please review `judgments.json`; disagreements are expected and welcome.
* **Pool-based.** Relevance is judged only among retrieved papers, so this measures *ranking*, not whether the
  providers found everything.
* **Skewed toward PubMed.** 59 of 80 relevant papers are PubMed records, probably because they have abstracts and
  so were easier to verify. That favours the baseline, whose first 20 slots are PubMed's.
* **Tiny sample.** 10 questions and 80 judged papers: differences of a few hundredths are noise.
* Do not tune the ranker against these 10 questions and then treat the result as proof of quality; add new
  questions (or hold some out) before drawing conclusions.

---

# Evidence extraction evaluation (Slice 3)

Separate from the retrieval evaluation above. It checks the rule-based evidence extractor against abstracts that were read by hand.

| File | What it is |
|---|---|
| `evidence_gold.json` | **Development set**: 10 papers drawn at random (seed 2026) from snapshot papers with an abstract, with expected values written from the text before the extractor was run on them |
| `evidence_holdout.json` | **Holdout set**: 8 more papers (seed 7001, none from the development set), expected values written before running the extractor |
| `run_evidence_eval.py` | Offline runner: `python evaluation/run_evidence_eval.py [--holdout] [--write]` |
| `EVIDENCE_RESULTS.md` | Combined report, written by `--write` |

Per field the outcome is one of: **correct**, **correct-null** (the abstract does not say it and the extractor correctly said "unavailable"),
**missed**, **wrong**, **fabricated** (a value where the abstract says nothing: the worst case). The runner also audits **all ~390 snapshot
papers** to confirm that every extracted value literally occurs in the text it cites, and reports field availability and latency.

**Read the results carefully.** The development set was used to fix defects, so its score is optimistic. The holdout's *first* measurement
(before any change made after seeing it) is the honest estimate: 47/64 fields correct (73%). Later holdout numbers are no longer unbiased.
With 8-10 abstracts, differences of a few points are noise, and the expected values are one reviewer's reading: please check them.

---

# Language-model evidence evaluation (Slice 4)

Compares the deterministic extractor with an open-weight model, on a third, separate set of papers.

| File | What it is |
|---|---|
| `evidence_llm_holdout.json` | 10 papers drawn at random (seed 9100) excluding the 18 earlier gold papers; expected values written before any extractor ran; **nothing was adjusted using this set** |
| `run_llm_evidence_eval.py` | Runs the model on those papers (or re-grades a saved run with `--replay`) and scores **rule-based, llm-only (after verification) and hybrid** side by side, plus hallucination counts and latency |
| `live_smoke_llm.py` | By-hand live check: one model request, then `/research` latency with the model off vs on |
| `llm_runs/` | Raw model answers of each run (created by the runner; no keys or endpoints are stored) |
| `LLM_EVIDENCE_RESULTS.md` | Status and measurements |

**No model has been run, so there are no model accuracy or latency numbers.** `LLM_EVIDENCE_RESULTS.md` records what was measured instead: the
deterministic baseline on this set, the code's own overhead and concurrency behaviour against a stand-in endpoint, and the verifier's behaviour on
synthetic hallucinations. To evaluate a real model, set `LLM_BASE_URL`, `LLM_MODEL` (and `LLM_API_KEY`) and run the two scripts; neither is part of
the normal test suite, and both refuse to call anything if no model is configured.

Hallucination is reported separately from accuracy: how often the model claimed something the paper does not state, how many such claims the
verifier blocked, and how many leaked into evidence. A model that fills fewer fields but never leaks one is preferable to one that fills every field.

# Cited synthesis evaluation (Slice 5)

`run_synthesis_eval.py` sends each of the 10 questions, with ITS OWN frozen snapshot papers (deduplicated and ranked
as the app does, top 8 with an abstract), to the configured model once, plus 3 **control cases** in which a question is
paired with an unrelated question's papers (c01: mindfulness/depression with kinesio-taping papers; c02: online
learning with dry-needling papers; c03: HIIT/diabetes with sleep-deprivation papers). The right answer to a control
case is `insufficient_evidence`. Raw answers go to `llm_runs/` (no key, no endpoint) and can be re-graded offline with
`--replay`.

**Automatic checks:** claims returned / kept / rejected (with reasons), citation validity, control-case behaviour,
tokens, per-request latency.

**Groundedness is judged by hand** in `synthesis_judgments.json`, one judgment per kept claim. The rules below were
written before any synthesis output was seen:

* **supported**: the quoted text, read in the context of its abstract, states what the claim says. A synthesis claim
  is supported only if every cited paper supports its part. Hedged wording ("may", "suggests") is fine if the paper
  hedges too.
* **partly**: the gist is supported but the claim overstates or generalises (for example one trial presented as "the
  evidence", a subgroup as everyone, "reduces" where the paper says "no significant difference" for part of it), or
  one part of a multi-part claim is unsupported.
* **unsupported**: the quotes do not say it, say the opposite, or the claim answers the question from papers that
  are about something else.

Judge from the quotes and abstracts only, not from outside knowledge of the topic. The judgments are an AI
assistant's reading unless marked otherwise; a human should spot-check a sample before the numbers are quoted.
