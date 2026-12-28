"""Evaluate the cited synthesis (Slice 5) on the fixed question set, using the frozen provider snapshot.

    # run against YOUR configured model (needs LLM_BASE_URL, LLM_MODEL, LLM_API_KEY in the environment or .env):
    python evaluation/run_synthesis_eval.py [--set dev|test] [--pause 60] [--write-sheet]

    # re-grade a saved run offline (no network, no key), including the hand judgments if they exist:
    python evaluation/run_synthesis_eval.py --replay evaluation/llm_runs/<file>.jsonl [--write]

Sets:
  dev    q01..q10 (questions.json / pools.json) + controls c01..c03. Seen while building Slice 5: improvements were designed on it.
  test   t01..t10 (questions_test.json / pools_test.json, frozen 2026-12-28) + controls tc01..tc02. Used only to MEASURE.
Each question uses ITS OWN snapshot papers (deduplicated and ranked as the app does). A CONTROL case pairs a question with the
papers of an unrelated question: the right answer is "insufficient_evidence".

Automatic measures: claims returned / kept / rejected (with reasons), citation validity (every cited paper must be one of
that case's retrieved papers), control-case behaviour, tokens and per-request latency. GROUNDEDNESS (does each kept quote
support its claim's meaning?) cannot be checked by code: `--write-sheet` writes `synthesis_judgments.json` for a human to
fill in (supported / partly / unsupported per claim), and the report then includes those judgments.

Requests are sent one at a time with a pause between them (outside the timed part) so a small free-tier token limit is
not exceeded. Nothing here runs in the test suite, and no API key or endpoint is ever written to disk.
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # make `app` importable

from app.config import Settings  # noqa: E402
from app.llm.base import LLMError, parse_json_object  # noqa: E402
from app.llm.open_weight import OpenWeightLLMProvider  # noqa: E402
from app.schemas.paper import Paper  # noqa: E402
from app.services.deduplicator import deduplicate  # noqa: E402
from app.services.evidence.rule_based import RuleBasedEvidenceExtractor  # noqa: E402
from app.services.query_processor import process_question  # noqa: E402
from app.services.ranker import rank_papers  # noqa: E402
from app.services.comparison import DEFAULT_TASK  # noqa: E402
from app.services.synthesis import SYNTHESIS_JSON_SCHEMA, SYSTEM_PROMPT, EvidenceSynthesizer, build_user_prompt, ground_synthesis, select_papers  # noqa: E402
from app.services.verification import SYSTEM_PROMPT as CHECK_PROMPT  # noqa: E402
from app.services.verification import ClaimVerifier  # noqa: E402
from app.llm.base import LLMResponse  # noqa: E402

RUNS_DIR = HERE / "llm_runs"
# Per set: question file, snapshot file, judgment sheet, and controls as (case id, question from, papers from).
SETS = {
    "dev": ("questions.json", "pools.json", "synthesis_judgments.json", [("c01", "q05", "q02"), ("c02", "q10", "q07"), ("c03", "q06", "q09")]),
    "test": ("questions_test.json", "pools_test.json", "synthesis_judgments_test.json", [("tc01", "t02", "t08"), ("tc02", "t08", "t09")]),
    # Comparisons: for the first six test questions, the two best-ranked papers that have an abstract.
    "compare": ("questions_test.json", "pools_test.json", "comparison_judgments.json", []),
}
COMPARE_QUESTIONS = ("t01", "t02", "t03", "t04", "t05", "t06")
JUDGMENTS = ("supported", "partly", "unsupported")


@dataclass
class RawResult:
    case: str
    text: str | None
    error: str | None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: float | None = None
    # Full-pipeline runs (drafting + verification + retries): every model call, in order, as
    # {"role": "draft"|"check", "text", "error", "prompt_tokens", "completion_tokens", "latency_ms"}. None for drafting-only runs.
    calls: list[dict] | None = None


class Recorder:
    """Wraps a real provider and records every call, so the run can be replayed offline through the real code."""

    def __init__(self, inner, calls: list[dict]) -> None:
        self.inner, self.calls, self.name, self.model = inner, calls, inner.name, inner.model

    async def generate(self, *, system, user, schema=None):
        role = "check" if system == CHECK_PROMPT else "draft"
        started = time.perf_counter()
        try:
            response = await self.inner.generate(system=system, user=user, schema=schema)
        except LLMError as exc:
            self.calls.append({"role": role, "text": None, "error": exc.kind, "latency_ms": (time.perf_counter() - started) * 1000})
            raise
        self.calls.append({"role": role, "text": response.text, "error": None, "prompt_tokens": response.prompt_tokens,
                           "completion_tokens": response.completion_tokens, "latency_ms": (time.perf_counter() - started) * 1000})
        return response


class Replayer:
    """Gives back recorded calls in order, per role; a recorded failure is raised again."""

    name = "llm"

    def __init__(self, calls: list[dict], model: str) -> None:
        self.model = model
        self.queues = {role: [c for c in calls if c["role"] == role] for role in ("draft", "check")}

    async def generate(self, *, system, user, schema=None):
        queue = self.queues["check" if system == CHECK_PROMPT else "draft"]
        if not queue:
            raise LLMError("bad_response", "no recorded call left to replay")
        call = queue.pop(0)
        if call["error"]:
            raise LLMError(call["error"], "recorded failure")
        return LLMResponse(text=call["text"], model=self.model, prompt_tokens=call.get("prompt_tokens"), completion_tokens=call.get("completion_tokens"))


def pipeline(provider, case: dict, top_k: int) -> EvidenceSynthesizer:
    """The same objects the app builds (main.py), around `provider`."""
    compare = case.get("mode") == "compare"
    return EvidenceSynthesizer(provider, top_k=4 if compare else top_k, verifier=ClaimVerifier(provider, full_text=compare),
                               mode="compare" if compare else "answer")


def build_cases(top_k: int, set_name: str = "dev") -> dict[str, dict]:
    """Each case: the question, the ranked papers it would get, and the labelled papers the model is shown."""
    questions_file, pools_file, _, controls = SETS[set_name]
    questions = {q["id"]: q["question"] for q in json.loads((HERE / questions_file).read_text(encoding="utf-8"))}
    pools = json.loads((HERE / pools_file).read_text(encoding="utf-8"))["questions"]

    def ranked(qid: str) -> list[Paper]:
        raw = [Paper(**d) for provider in ("pubmed", "crossref") for d in pools[qid]["providers"][provider]]
        return rank_papers(process_question(questions[qid]).search_query, deduplicate(raw))

    if set_name == "compare":
        rules = RuleBasedEvidenceExtractor()
        cases = {}
        for qid in COMPARE_QUESTIONS:
            two = select_papers(ranked(qid), 2)
            cases[f"cmp-{qid}"] = {"question": f"{DEFAULT_TASK} Research context: {questions[qid]}", "papers": two, "control": False,
                                   "mode": "compare", "evidence": {p.id: rules.extract_sync(p) for p in two},
                                   "labelled": [(f"P{i}", p) for i, p in enumerate(two, 1)]}
        return cases

    cases = {qid: {"question": questions[qid], "papers": ranked(qid), "control": False} for qid in sorted(questions)}
    for cid, question_from, papers_from in controls:
        cases[cid] = {"question": questions[question_from], "papers": ranked(papers_from), "control": True}
    rules = RuleBasedEvidenceExtractor()
    for case in cases.values():
        case["evidence"] = {p.id: rules.extract_sync(p) for p in case["papers"]}
        case["labelled"] = [(f"P{i}", p) for i, p in enumerate(select_papers(case["papers"], top_k), 1)]
    return cases


async def collect_pipeline(settings: Settings, cases: dict[str, dict], pause: float) -> list[RawResult]:
    """Run the app's full pipeline per case (drafting, checks, verification, retries) and record every model call."""
    results = []
    async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
        drafting = OpenWeightLLMProvider(client, settings.model_copy(update={"llm_max_output_tokens": settings.synthesis_max_output_tokens}))
        checking = OpenWeightLLMProvider(client, settings)
        made_requests = False
        for cid, case in cases.items():
            if made_requests:
                await asyncio.sleep(pause)  # outside every timed part
            calls: list[dict] = []
            draft, check = Recorder(drafting, calls), Recorder(checking, calls)
            synthesizer = pipeline(draft, case, settings.synthesis_top_k)
            synthesizer._verifier = ClaimVerifier(check, full_text=case.get("mode") == "compare")
            error = None
            try:
                await synthesizer.synthesize(case["question"], case["papers"], case["evidence"])
            except LLMError as exc:
                error = exc.kind
            made_requests = bool(calls)
            results.append(RawResult(case=cid, text=None, error=error, calls=calls,
                                     prompt_tokens=sum(c.get("prompt_tokens") or 0 for c in calls),
                                     completion_tokens=sum(c.get("completion_tokens") or 0 for c in calls),
                                     latency_ms=sum(c["latency_ms"] for c in calls)))
            print(f"  {cid}: {error or 'ok'} ({len(calls)} calls, {results[-1].latency_ms:.0f} ms)", flush=True)
    return results


async def collect(settings: Settings, cases: dict[str, dict], pause: float) -> list[RawResult]:
    results = []
    async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
        provider = OpenWeightLLMProvider(client, settings)
        for n, (cid, case) in enumerate(cases.items()):
            if n:
                await asyncio.sleep(pause)  # outside the timed part
            user = build_user_prompt(case["question"], case["labelled"], case["evidence"])
            started = time.perf_counter()
            try:
                answer = await provider.generate(system=SYSTEM_PROMPT, user=user, schema=SYNTHESIS_JSON_SCHEMA)
            except LLMError as exc:
                results.append(RawResult(cid, None, exc.kind, latency_ms=(time.perf_counter() - started) * 1000))
            else:
                results.append(RawResult(cid, answer.text, None, answer.prompt_tokens, answer.completion_tokens, (time.perf_counter() - started) * 1000))
            print(f"  {cid}: {results[-1].error or 'ok'} ({results[-1].latency_ms:.0f} ms)", flush=True)
    return results


def save_run(results: list[RawResult], settings: Settings, top_k: int, pause: float, set_name: str = "dev", pipeline_name: str = "draft-only") -> Path:
    RUNS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    slug = "".join(c if c.isalnum() else "-" for c in (settings.llm_model or "model"))
    path = RUNS_DIR / f"{stamp}_synthesis_{set_name}_{slug}.jsonl"
    meta = {"_meta": {"kind": "synthesis", "set": set_name, "model": settings.llm_model, "response_format": settings.llm_response_format,
                      "reasoning_effort": settings.llm_reasoning_effort, "max_output_tokens": settings.llm_max_output_tokens,
                      "draft_max_output_tokens": settings.synthesis_max_output_tokens,
                      "top_k": top_k, "pause_seconds": pause, "recorded_at": stamp, "pipeline": pipeline_name}}  # no endpoint, no key
    path.write_text("\n".join([json.dumps(meta)] + [json.dumps(asdict(r)) for r in results]) + "\n", encoding="utf-8")
    return path


def load_run(path: Path) -> tuple[dict, list[RawResult]]:
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return lines[0]["_meta"], [RawResult(**entry) for entry in lines[1:]]


# ---------------------------------------------------------------------------------------------
# Grading (pure, offline, deterministic apart from the hand judgments it reads)
# ---------------------------------------------------------------------------------------------


def grade(cases: dict[str, dict], raws: list[RawResult], model: str, top_k: int = 8) -> dict:
    graded: dict[str, dict] = {}
    reasons: Counter = Counter()
    for raw in raws:
        case = cases[raw.case]
        entry = {"control": case["control"], "error": raw.error, "latency_ms": raw.latency_ms,
                 "tokens": (raw.prompt_tokens, raw.completion_tokens), "synthesis": None, "report": None}
        if raw.calls is not None:  # a full-pipeline run: replay it through the same code the app uses
            try:
                synthesis, report = asyncio.run(pipeline(Replayer(raw.calls, model), case, top_k)
                                                .synthesize_with_report(case["question"], case["papers"], case["evidence"]))
            except LLMError as exc:
                entry["error"] = exc.kind
            else:
                retrieved = {p.id for p in case["papers"]}
                entry["citations_valid"] = all(pid in retrieved for c in synthesis.claims for pid in c.paper_ids)
                entry["synthesis"], entry["report"], entry["kept"] = synthesis, report, len(synthesis.claims)
                reasons.update(report.rejected + report.verification_dropped)
        elif raw.text is not None:
            try:
                synthesis, report = ground_synthesis(parse_json_object(raw.text), case["labelled"], f"llm:{model}")
            except LLMError as exc:
                entry["error"] = exc.kind
            else:
                retrieved = {p.id for p in case["papers"]}
                entry["citations_valid"] = all(pid in retrieved for c in synthesis.claims for pid in c.paper_ids)
                entry["synthesis"], entry["report"] = synthesis, report
                reasons.update(report.rejected)
        graded[raw.case] = entry
    return {"cases": graded, "reasons": reasons}


def judgment_sheet(result: dict, cases: dict[str, dict], existing: dict) -> dict:
    """One row per kept claim, keeping any judgment already written for the same case and claim text."""
    sheet = {}
    for cid, entry in result["cases"].items():
        old = {row["text"]: row for row in existing.get(cid, {}).get("claims", [])}
        rows = []
        for claim in entry["synthesis"].claims if entry["synthesis"] else []:
            rows.append({"text": claim.text, "kind": claim.kind,
                         "citations": [{"paper_id": s.paper_id, "quote": s.quote.text} for s in claim.sources],
                         "judgment": old.get(claim.text, {}).get("judgment"), "note": old.get(claim.text, {}).get("note", "")})
        sheet[cid] = {"question": cases[cid]["question"], "control": cases[cid]["control"],
                      "status": entry["synthesis"].status if entry["synthesis"] else f"failed ({entry['error']})", "claims": rows}
    return sheet


def render(result: dict, meta: dict, sheet: dict | None) -> str:
    cases = result["cases"]
    lines = [f"Model: `{meta.get('model')}` | format: {meta.get('response_format')} | reasoning effort: {meta.get('reasoning_effort') or 'default'} "
             f"| max output tokens: {meta.get('max_output_tokens')} | top-k: {meta.get('top_k')} | recorded {meta.get('recorded_at')}", "",
             "| Case | Control? | Status | Claims returned | Kept | Rejected | Prompt / completion tokens | Latency |", "|---|---|---|--:|--:|--:|---|--:|"]
    for cid, e in cases.items():
        s, r = e["synthesis"], e["report"]
        status = s.status if s else f"failed: {e['error']}"
        kept = e.get("kept", r.accepted) if r else None
        counts = (r.returned, kept, r.returned - kept) if r else ("-", "-", "-")
        tokens = f"{e['tokens'][0]} / {e['tokens'][1]}" if e["tokens"][0] is not None else "-"
        lines.append(f"| {cid} | {'yes' if e['control'] else ''} | {status} | {counts[0]} | {counts[1]} | {counts[2]} | {tokens} | {e['latency_ms']:.0f} ms |")

    ok = [e for e in cases.values() if e["synthesis"]]
    real = [e for e in ok if not e["control"]]
    controls = [e for e in cases.values() if e["control"]]
    returned = sum(e["report"].returned for e in ok)
    kept = sum(e.get("kept", e["report"].accepted) for e in ok)
    lines += ["", "### Automatic checks",
              f"* Requests that failed: {sum(1 for e in cases.values() if not e['synthesis'])} of {len(cases)}",
              f"* Claims returned: {returned}; **kept after all checks: {kept}**; rejected: {returned - kept}",
              f"* Citation validity (every cited paper is one of that case's retrieved papers): "
              f"**{sum(1 for e in ok if e['citations_valid'])} of {len(ok)} answers**",
              f"* Real questions answered: {sum(1 for e in real if e['synthesis'].status == 'answered')} of {len(real)}; "
              f"marked insufficient: {sum(1 for e in real if e['synthesis'].status == 'insufficient_evidence')}",
              f"* Control cases marked insufficient_evidence: **{sum(1 for e in controls if e['synthesis'] and e['synthesis'].status == 'insufficient_evidence')} "
              f"of {len(controls)}**; claims kept on control cases: {sum(e.get('kept', e['report'].accepted) for e in controls if e['report'])}"]
    if result["reasons"]:
        lines += ["* Why claims were rejected:"] + [f"    * {n} x {why}" for why, n in result["reasons"].most_common()]
    kinds = Counter(c.kind for e in ok for c in e["synthesis"].claims)
    lines.append(f"* Kept claims by kind: {dict(kinds)}")

    latencies = sorted(e["latency_ms"] for e in ok)
    if latencies:
        lines += ["", "### Latency and size",
                  f"* Per request (one per question; timed around the HTTP call only, may include one retry after HTTP 429): "
                  f"median {statistics.median(latencies):.0f} ms, max {latencies[-1]:.0f} ms (n={len(latencies)})",
                  f"* Tokens: {sum(e['tokens'][0] or 0 for e in ok)} prompt, {sum(e['tokens'][1] or 0 for e in ok)} completion "
                  f"(per request: prompt {min(e['tokens'][0] or 0 for e in ok)}-{max(e['tokens'][0] or 0 for e in ok)}, "
                  f"completion {min(e['tokens'][1] or 0 for e in ok)}-{max(e['tokens'][1] or 0 for e in ok)})"]

    if sheet:
        rows = [row for case in sheet.values() for row in case["claims"]]
        judged = [row for row in rows if row["judgment"] in JUDGMENTS]
        lines += ["", "### Groundedness (hand-judged)"]
        if len(judged) < len(rows):
            lines.append(f"* **Incomplete:** {len(judged)} of {len(rows)} kept claims judged.")
        if judged:
            total = Counter(row["judgment"] for row in judged)
            lines.append("* All judged claims: " + ", ".join(f"{k} {total.get(k, 0)}" for k in JUDGMENTS) + f" (n={len(judged)})")
            for kind in ("direct", "synthesis", "inference"):
                by_kind = Counter(row["judgment"] for row in judged if row["kind"] == kind)
                if by_kind:
                    lines.append(f"    * {kind}: " + ", ".join(f"{k} {by_kind.get(k, 0)}" for k in JUDGMENTS))
            flagged = [(cid, row) for cid, case in sheet.items() for row in case["claims"] if row["judgment"] in ("partly", "unsupported")]
            if flagged:
                lines += ["", "Claims judged partly supported or unsupported:"]
                lines += [f"* `{cid}` ({row['judgment']}, {row['kind']}): {row['text']} *{row['note']}*" for cid, row in flagged]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--replay", type=Path, help="re-grade a saved run (no network, no key)")
    parser.add_argument("--set", choices=sorted(SETS), default="dev", help="question set for a new run (a replay uses the run's own set)")
    parser.add_argument("--pause", type=float, default=60.0, help="seconds between requests (free-tier token limits)")
    parser.add_argument("--write-sheet", action="store_true", help="write/refresh synthesis_judgments.json (keeps existing judgments)")
    parser.add_argument("--sheet", help="judgment sheet file name in evaluation/ (default: the set's own sheet)")
    parser.add_argument("--write", action="store_true", help="write evaluation/SYNTHESIS_RUN[_<set>].md")
    parser.add_argument("--draft-only", action="store_true", help="old style: record only the drafting request (no verification)")
    args = parser.parse_args()

    if args.replay:
        meta, raws = load_run(args.replay)
    else:
        settings = Settings()  # NCBI_EMAIL is required by Settings; set it to anything for this script
        if not settings.llm_configured:
            print("No language model is configured. Set LLM_BASE_URL and LLM_MODEL (and LLM_API_KEY) in the environment or "
                  "backend/.env, then run again. Nothing was called.", file=sys.stderr)
            return 2
        cases = build_cases(settings.synthesis_top_k, args.set)
        if args.draft_only:
            raws = asyncio.run(collect(settings.model_copy(update={"llm_max_output_tokens": settings.synthesis_max_output_tokens}), cases, args.pause))
        else:
            raws = asyncio.run(collect_pipeline(settings, cases, args.pause))
        path = save_run(raws, settings, settings.synthesis_top_k, args.pause, args.set, "draft-only" if args.draft_only else "full")
        print("raw answers saved to", path)
        meta = load_run(path)[0]

    set_name = meta.get("set", "dev")  # runs recorded before sets existed are dev runs
    sheet_path = HERE / SETS[set_name][2]
    if args.sheet:
        sheet_path = HERE / args.sheet
    cases = build_cases(meta["top_k"], set_name)
    result = grade(cases, raws, meta.get("model") or "llm", meta.get("top_k", 8))
    existing = json.loads(sheet_path.read_text(encoding="utf-8")) if sheet_path.exists() else {}
    sheet = judgment_sheet(result, cases, existing)
    if args.write_sheet:
        sheet_path.write_text(json.dumps(sheet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("wrote", sheet_path)
    report = render(result, meta, sheet if sheet_path.exists() else None)
    print("\n" + report)
    if args.write:
        (HERE / ("SYNTHESIS_RUN.md" if set_name == "dev" else f"SYNTHESIS_RUN_{set_name}.md")).write_text("# Synthesis run (generated by run_synthesis_eval.py)\n\n" + report + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
