# Cited synthesis results (Slice 5)

Hand-written summary of the measured run. The generated tables are in `SYNTHESIS_RUN.md`; the raw model answers are in
`llm_runs/20261225T065555Z_synthesis_openai-gpt-oss-20b.jsonl` and the claim-by-claim judgments in
`synthesis_judgments.json`. Re-grade offline with:

```bash
python evaluation/run_synthesis_eval.py --replay evaluation/llm_runs/20261225T065555Z_synthesis_openai-gpt-oss-20b.jsonl
```

## Setup

| | |
|---|---|
| Model / host | `openai/gpt-oss-20b` on Groq (free tier), `json_object`, temperature 0, `reasoning_effort=low`, `max_tokens` 3000 |
| Cases | the 10 retrieval questions with their own frozen snapshot papers (top 8 with an abstract), plus 3 control cases (a question with an unrelated question's papers) |
| Date | 2026-12-25 (UTC); one request per case, 65 s apart |
| Judging rules | `README.md`, "Cited synthesis evaluation", written before any output was seen |

One run, one model, 13 cases, 45 judged claims: small. Treat differences of a few claims as noise.

## 1. Automatic checks

| Measure | Result |
|---|---|
| Requests that failed | **0 of 13** |
| Citation validity (every cited paper is one of that case's retrieved papers) | **13 of 13 answers** (also enforced by the schema) |
| Control cases answered "insufficient_evidence" | **3 of 3**, with 0 claims |
| Real questions answered | 9 of 10 (q06 became insufficient_evidence: all 13 of its claims failed the checks) |
| Claims returned / kept | 70 / **41 as first measured** (45 after the dash fix below) |
| Kept claims by kind | **all `direct`**: no `synthesis` claim survived |

Why claims were rejected (first measurement, 29 rejections): 13 quote not verbatim in the cited paper, 5 a "synthesis"
claim citing only one paper, 5 more claims than allowed (q06 returned 13), 4 empty items instead of claims, 2 a number
not in the quotes.

**The 21 failing quotes behind those 13 claims, read one by one:** 8 contained "..." (text left out), 6 differed only in a dash character
(the model writes U+2011 non-breaking hyphens), 3 tidied Crossref markup leftovers (`(\np\n<` written as `(p <`),
2 silently corrected a typo in the paper ("and advantage", "face-to-dace"), 2 changed punctuation or a bracket
(a claim can cite several quotes, and two quotes had both a dash and another difference).

**Fix made after seeing this run:** the quote locator (shared with Slice 4) now treats Unicode dashes as `-`, like it
already ignored spacing and case; every other difference is still rejected. Re-grading the same raw answers keeps 45
claims (4 more, all in q01). The Slice 4 evaluation re-graded with the fix is unchanged (69/80, same 4 leaks). The 41 is
the unbiased first measurement; the 45 is after a fix informed by this run.

## 2. Groundedness (hand-judged, 45 kept claims)

| Judgment | Claims |
|---|--:|
| supported | **34 (76%)** |
| partly supported | 8 (18%) |
| unsupported | **3 (7%)** |

On the 41 claims kept before the dash fix: supported 31, partly 8, unsupported 2.

**The target set before the run was at least 90% supported: it was not met.** Claims with a number not in their
quotes: 0 kept (2 were rejected by the check).

The 3 unsupported claims, each with a real, verbatim quote that does not say what the claim says:

* q01: "Exercise therapy reduces pain and improves functional limitations ..." cites a review's **objective** ("is to
  assess the impact of exercise treatment on pain").
* q04: "Rehabilitation after TKA typically includes functional exercises ..." cites the list of outcomes analysed in a
  cryoneurolysis study.
* q05: "Mindfulness meditation shows promising but limited long-term effects ..." cites a follow-up that found **no
  differences between groups**.

The 8 partly supported claims mostly add a finding that is in the abstract but not in the quote (3), use causal wording
for a correlation (1), cite one paper that supports the claim and one that does not (2), or describe a modelling paper as
an observed effect (1), or upgrade a "promising trend" to an improvement (1).

**Judging caveats.** The judgments are an AI assistant's reading (the same assistant that built the system), from the
quotes and abstracts only, and have not been spot-checked by a human. One clarification was made after seeing outputs
and is recorded in `synthesis_judgments.json`: descriptive detail from the same abstract is accepted, an additional
finding is not. A claim that repeats a paper's own conclusion was judged supported even when that conclusion overstates
the paper's results (4 cases are noted: a cryoneurolysis paper whose opioid difference was not significant, a dry-needling
trial concluding superiority over placebo despite no significant Group x Time interaction, and two single-group studies). Groundedness here means "faithful to the cited paper", not "true".

## 3. What the answers are like

* **Lists of single-paper findings, not synthesis.** All 45 kept claims are `direct`. The model labelled 5 single-paper
  conclusions as `synthesis` (rejected), and when it did cite two papers for one claim, it used the `direct` label.
* **Study quality is not weighed.** Claims from a 13-person uncontrolled study and from a 280-study meta-analysis read
  the same way; the answer does not say which evidence is stronger.
* **Relevance drift.** For "online learning vs face-to-face", 3 of 7 claims are about *blended* learning.
* **Over-production.** Twice the model returned more claims than allowed (13 and 15) with many failing quotes.

## 4. Latency and tokens

| Measurement | Result |
|---|---|
| One synthesis request (13 cases, timed around the HTTP call) | **median 1.43 s**, max 2.41 s |
| Tokens per request | prompt 2,867 to 4,807; completion 30 to 1,087 (controls about 30) |
| Live `/research`, model off vs synthesis on (2 questions, **1 run each**, extraction off) | 8.42 -> 12.47 s and 6.22 -> 7.15 s (+4.1 s, +0.9 s) |

The live numbers are single runs: PubMed and Crossref alone vary by several seconds between calls, so they show only
that synthesis adds roughly one model request to the response time. One synthesis request uses about 3,000 to 6,000
tokens, so Groq's free tier (8,000 tokens per minute) allows about one `/research` per minute with synthesis on and model
extraction off.

## 5. Slice 5b: the hardened pipeline, measured blind on unseen questions (2026-12-28)

**Set-up.** The 10 test questions (`questions_test.json`, `pools_test.json`, frozen 2026-12-28, never used to design anything) plus 2
control cases, same model and settings. Old version = drafting + code checks as in section 1 (run `20261228T112721Z`). New version
= the full Slice 5b pipeline: new prompt, aim/null-result checks, relevance gate, second-pass verifier, one retry on an unusable
reply (run `20261228T131644Z`; every model call is recorded and replayed through the app's code). The kept claims of BOTH runs were
pooled, shuffled and judged with the version hidden (`blind_pool.py`, `synthesis_blind_test.json`, key in `synthesis_blind_key.json`),
then unblinded. The test questions had been seen only as automatic statistics, never claim by claim, before the new version ran.

| | old version | **new version** |
|---|--:|--:|
| failed requests | 0 / 12 | 0 / 12 |
| citation validity | 12 / 12 | 12 / 12 |
| control cases answered "insufficient" | 2 / 2 | 2 / 2 (no model request at all) |
| real questions answered | 10 / 10 | 9 / 10 |
| statements kept | 42 | 22 |
| multi-paper (`synthesis`) statements kept | 3 | 9 |
| **supported** | 29 (69%) | **18 (82%)** |
| partly supported | 12 | 4 |
| **unsupported** | 1 | **0** |

**Reading it:** fewer wrong or overstated statements and more genuine cross-paper statements, at the cost of about half as many
statements. **The 90% target is still not met.** 22 statements is a small sample (18 of 22: a 95% Wilson interval of about 61% to 93%). The remaining "partly" cases: causal wording for associations, a paper's condition or hedge dropped, an
extra finding not in the quote. Judged by the AI assistant that built the system; one shared statement appeared in both runs.

**Comparisons** (`POST /compare` pipeline, 6 pairs = the top two papers of t01-t06, run `20261228T132327Z`, judged unblinded,
`comparison_judgments.json`): 0 failed requests; 4 pairs answered, 2 honestly "insufficient"; 5 statements kept of 24, **3 supported,
2 partly** ("both papers ..." where only one quote showed it), 0 unsupported. Very small; not yet a reliable feature.

**Fixed after this run (not yet measured):** spelled-out counts ("nine trials") are now checked like digits, a live miss; bare
labels ("P1 found ...") in statements are replaced by readable names ("Smith et al. (2024)").
