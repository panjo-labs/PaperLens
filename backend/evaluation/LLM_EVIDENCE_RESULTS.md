# Language-model evidence extraction results (Slice 4)

Hand-written summary of measured runs. `run_llm_evidence_eval.py --write` regenerates only the table section and would
replace this file; re-grade the saved run instead with:

```bash
python evaluation/run_llm_evidence_eval.py --replay evaluation/llm_runs/20261224T182150Z_openai-gpt-oss-20b.jsonl
```

## Setup of the measured run

| | |
|---|---|
| Model / host | `openai/gpt-oss-20b` on Groq (`https://api.groq.com/openai/v1`), free tier |
| Request | `json_object` format, temperature 0, `max_tokens` 1500, **`reasoning_effort=low`** |
| Gold set | `evidence_llm_holdout.json`: 10 papers, read before any extractor ran, never tuned on |
| Date | 2026-12-24 (UTC) |
| Throttle for this run only | 1 request at a time, at most 1 every 30 s (to fit the free tier's token limit, see below) |

`LLM_RESPONSE_FORMAT=json_schema` was **not** exercised. Ten papers is a tiny sample: differences of a few fields are noise.

## 1. The first run failed: what the default settings do on this host

With the shipped defaults (4 concurrent requests, reasoning effort unset, `max_tokens` 1500) **all 10 calls failed**
(run `20261224T181527Z`): 6 x `rate_limited`, 2 x `bad_request`, 2 x `bad_response`. Causes, from Groq's own responses:

* **Rate limit.** This key's limits are **8,000 tokens per minute** and **100 requests** (`x-ratelimit-*` headers; the
  request window reset after about 1.5 h, consistent with a daily cap). Four concurrent requests exceed the token limit at once.
* **Truncated output.** gpt-oss is a reasoning model. At the default effort its hidden reasoning used the whole 1500-token
  budget (`finish_reason=length`, verified by replaying one of the `bad_request` papers). The provider refuses cut-off
  answers (`bad_response`); that Groq's HTTP 400s were also truncations is likely but was not confirmed for each paper. With `reasoning_effort=low` the same paper used 332 output
  tokens (154 of them reasoning) and returned valid JSON. All 18 later direct requests at `low` (diagnostic, evaluation, latency) finished normally, and none of the
  `/research` failures below was a truncation.

The failed run changed nothing: the hybrid equalled the rule-based result exactly, as designed.

## 2. Accuracy on the held-out set (the valid run, `20261224T182150Z`)

Cells are 'correct / total' with wrong / fabricated counts when non-zero. "Fabricated" means a value where the gold
answer is "not stated".

| Field | rule-based | llm-only (verified) | hybrid |
|---|---|---|---|
| study_design | 9/10 / 1 wrong | 9/10 / 1 wrong | 9/10 / 1 wrong |
| participants | 9/10 | 9/10 / 1 fabricated | 9/10 / 1 fabricated |
| studies | 7/10 | 8/10 | 9/10 |
| population | 9/10 | 7/10 / 1 wrong / 1 fabricated | 8/10 / 1 wrong / 1 fabricated |
| intervention | 7/10 / 1 wrong | 6/10 / 1 fabricated | 8/10 / 1 wrong / 1 fabricated |
| comparator | 6/10 / 1 wrong | 10/10 | 9/10 / 1 wrong |
| outcomes | 6/10 / 1 wrong | 7/10 / 2 wrong / 1 fabricated | 8/10 / 1 wrong / 1 fabricated |
| limitations_stated | 9/10 | 8/10 | 9/10 |
| statistics (recall) | 5/6 | 6/6 | 6/6 |
| **all fields** | **62/80 (78%)** | **64/80 (80%)** | **69/80 (86%)** |

| Error type (all fields) | rule-based | hybrid |
|---|--:|--:|
| wrong | 4 | 5 |
| fabricated | **0** | **4** |

Where the +7 comes from: the model filled 16 fields the rules left empty: **11 correct, 1 wrong, 4 fabricated**. All 11
correct fills reach the hybrid. Net: +11 correct, -4 correct "not stated" answers lost.

## 3. Grounding and hallucination

* The model returned 63 field values; **48 passed verification, 15 were rejected** (4 value not in its quote, 3 quote does
  not state that design, 2 quote not verbatim in the paper, 2 quote is not a limitation, 3 numbers not in the quote,
  1 no value in the quote).
* Claims on fields the paper does not state: **13**; blocked by the verifier: **9**; **leaked into evidence: 4**.
* No accepted value contained invented text: every leaked value is copied from the paper. The 4 leaks are
  **misreadings the verifier cannot detect**, because it checks that a value comes from its quote, not what the value means:

| Paper | Model value | Why it is wrong |
|---|---|---|
| `crossref:10.1111/j.1551-6709.2009.01032.x` (modelling paper) | intervention = "total sleep deprivation" | gold null; the gold note, written beforehand, calls this "debatable" |
| `pubmed:16416332` | population = the whole sentence "Subjects were divided into a creatine group (n=10) ..." | a sentence, not a population |
| `pubmed:38277195` (scoping review) | participants = 158 | 158 is the number of **articles** included |
| `pubmed:38277195` | outcomes = the list of technology functions | a scoping review of technologies measures no outcomes |

These papers are the only never-tuned set, so no verifier change was made in response; a fix needs a fresh gold set to
measure it on.

## 4. Rules versus model when both give a value (merge policy)

| Rule outcome | Model outcome | Count |
|---|---|--:|
| correct | correct | 19 |
| correct | wrong | 2 |
| wrong | correct | 3 |
| wrong | wrong | 1 |

"Rules win" kept 2 right answers and lost 3; on 25 overlapping fields this difference is noise.

## 5. Latency and token use

| Measurement | Result |
|---|---|
| One request, clean timing (6 holdout papers, sequential) | **median 1.11 s**, mean 1.14 s, max 1.27 s |
| Tokens per request (those 6) | prompt 1,004 to 1,289; completion 373 to 683 |
| Tokens per request (valid run, 10 papers) | 11,710 prompt + 5,993 completion = about 1,770 per paper |
| One request, live smoke sample abstract | 0.82 s (859 prompt / 321 completion) |
| `/research`, model off, 2 questions x 2 runs | medians 9.49 s and 5.40 s |
| `/research`, model on (defaults: top-N 5, 4 concurrent; `reasoning_effort=low`) | medians 12.27 s and 13.28 s (**+2.8 s and +7.9 s**) |
| Papers that got a model answer in those `/research` runs | **2 of 5 on every run**; 3 of 5 `rate_limited`, rule-based evidence kept, status `ok` with the failure listed |

The per-paper latency printed by the runner for the valid run (median 30.3 s) is **not model latency**: its timer includes
the 30 s throttle wait. The `/research` added time includes retries after HTTP 429.

**Top-N on this host:** five papers need about 5 x 1,770 = 8,850 tokens, more than the free tier's 8,000 tokens per minute,
and the live runs confirm it (3 of 5 rate-limited every time). On a higher tier this limit would differ; that was not measured.

## Earlier measurements that still hold

* **Baseline:** the rule-based extractor scores 62/80 (78%) on this set, 0 fabricated (identical in the valid run above).
* **Integration overhead** (local stand-in endpoint, not a model): prompt building + parsing + verification 2.2 ms per
  paper; with instant answers the model stage added no measurable time to `/research`.
* **Verifier vs synthetic hallucinations** (`tests/test_llm_extractor.py`, `tests/test_llm_evaluation.py`): every
  deliberately invented value or non-verbatim quote is rejected; a faithful simulated model is accepted on all 263 snapshot
  abstracts. The real run agrees on invented text (0 accepted) and adds what synthetic tests could not show: verbatim but
  misread values pass.
