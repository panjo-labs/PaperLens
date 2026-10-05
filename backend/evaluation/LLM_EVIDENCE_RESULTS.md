# Language-model evidence extraction results (Slice 4)

## Status: the language model has NOT been evaluated

**No open-weight model was run against these papers, so there are no model accuracy, hallucination or latency numbers.**
The environment this slice was built in had no API credentials for a hosted model and no local inference server, and
accounts or keys are not something to invent or create. Everything needed to produce the numbers is in place:

```bash
# put LLM_BASE_URL, LLM_MODEL (and LLM_API_KEY) in backend/.env, then, from backend/:
python evaluation/run_llm_evidence_eval.py --write       # model vs rules vs hybrid on the 10-paper held-out set
python evaluation/live_smoke_llm.py                       # one live request + /research latency, model off vs on
```

The run saves every raw model answer under `evaluation/llm_runs/` so results can be re-graded offline
(`--replay`). Until someone runs it, treat the model's accuracy as **unknown**.

## What WAS measured

### 1. The deterministic (Slice 3) extractor on the new held-out set

`evidence_llm_holdout.json`: 10 papers drawn at random (seed 9100), excluding the 18 earlier gold papers, read before any
extractor was run, and not used to adjust either extractor. This is the baseline the model must be compared against.

Gold set: 10 hand-read papers
| Field | correct | correct-null | missed | wrong | fabricated | accuracy |
|---|--:|--:|--:|--:|--:|--:|
| study_design | 4 | 5 | 0 | 1 | 0 | 9/10 (90%) |
| participants | 2 | 7 | 1 | 0 | 0 | 9/10 (90%) |
| studies | 1 | 6 | 3 | 0 | 0 | 7/10 (70%) |
| population | 6 | 3 | 1 | 0 | 0 | 9/10 (90%) |
| intervention | 6 | 1 | 2 | 1 | 0 | 7/10 (70%) |
| comparator | 3 | 3 | 3 | 1 | 0 | 6/10 (60%) |
| outcomes | 4 | 2 | 3 | 1 | 0 | 6/10 (60%) |
| limitations_stated | 1 | 8 | 1 | 0 | 0 | 9/10 (90%) |
| statistics (recall) | 5/6 found | | | | | 83% |
| **all fields** | | | | | | **62/80 (78%)** |

Its two instructive errors: it labels a study **protocol** as a randomized controlled trial, and takes
"KTT from randomized controlled trials" as an intervention. It fabricated nothing. 10 papers is a tiny sample: treat
differences of a few points as noise.

### 2. Integration overhead and concurrency (a local stand-in for the model endpoint)

A tiny local HTTP server speaking the same chat-completions protocol answered with canned, valid JSON after a **simulated**
delay, while PubMed and Crossref were real. This measures what *this code* adds, **not any model's speed**.

| Measurement | Result |
|---|---|
| Prompt building + JSON parsing + verification, per paper | **2.2 ms** (263 real abstracts) |
| Prompt size | median 3,085 characters (about 770 tokens), max 10,317 |
| `/research`, model off (2 questions x 2 runs) | median about 4.0 s |
| Model on (top-N 5), instant answers | median about 4.0 s (no measurable added time) |
| Model on (top-N 5), simulated 1.0 s per answer, concurrent | median about 5.8 s (about +1 to 2 s) |
| Model on (top-N 5), simulated 1.0 s per answer, concurrency 1 | about +5 s (shown by an earlier run: 9.1 s vs 3.8 s off) |

PubMed/Crossref timing varies by about 0.5 s between runs, so read these as ranges. One real finding: the original default
of 5 model requests per second spaced five requests 0.2 s apart and added about 0.9 s even with instant answers. The default
is now 20 per second, after which instant answers add nothing measurable.

### 3. The verification layer, tested against synthetic hallucinations

`tests/test_llm_extractor.py` and `tests/test_llm_evaluation.py` feed the verifier **deliberately fabricated** answers
(invented or summed sample sizes, paraphrased or outside-knowledge values, quotes that are not in the paper, unsupported
designs and limitations): every one is rejected and none reaches the evidence. A **faithful** simulated model (the rules' own
values, quoted) is accepted on all 263 real snapshot abstracts that have text, with no wrongful rejection. This shows the
verifier works as designed; it says nothing about how often a real model hallucinates.
