"""Compare deterministic extraction with open-weight-model extraction on the held-out set (Slice 4).

    # run against YOUR configured model (needs LLM_BASE_URL, LLM_MODEL, LLM_API_KEY in the environment or .env):
    python evaluation/run_llm_evidence_eval.py [--gold evidence_llm_holdout.json] [--concurrency 4] [--write]

    # re-grade a previous run offline from its saved raw answers (no network, no key):
    python evaluation/run_llm_evidence_eval.py --replay evaluation/llm_runs/<file>.jsonl [--write]

Three systems are scored against the hand-read expected values, field by field:
    rule-based   the Slice 3 deterministic extractor
    llm-only     the model's answers AFTER verification (an answer is kept only if it quotes the paper verbatim)
    hybrid       rule-based values, with verified model values filling the gaps (what the app uses)

Besides accuracy it reports HALLUCINATION numbers: how often the model claimed something the paper does not state (the
expected value is null), how many of those the verifier blocked, and how many leaked into the final evidence.

Every raw model answer is saved to evaluation/llm_runs/ so that results can be re-graded and audited without calling the
model again. Nothing here runs as part of the normal test suite, and no API key is ever written to disk.
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # make `app` importable
sys.path.insert(0, str(HERE))  # and run_evidence_eval

import run_evidence_eval as base_eval  # noqa: E402
from app.config import Settings  # noqa: E402
from app.llm.base import LLMError, parse_json_object  # noqa: E402
from app.llm.open_weight import OpenWeightLLMProvider  # noqa: E402
from app.schemas.evidence import Evidence  # noqa: E402
from app.services.evidence.hybrid import merge_llm_evidence  # noqa: E402
from app.services.evidence.llm_extractor import EVIDENCE_JSON_SCHEMA, SYSTEM_PROMPT, build_user_prompt, ground  # noqa: E402
from app.services.evidence.rule_based import RuleBasedEvidenceExtractor  # noqa: E402

SYSTEMS = ("rule-based", "llm-only", "hybrid")
FIELDS = base_eval.FIELDS
RUNS_DIR = HERE / "llm_runs"


@dataclass
class RawResult:
    """One model answer exactly as received (or the error that replaced it)."""

    id: str
    text: str | None
    error: str | None  # an LLMError kind, e.g. "timeout"
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: float | None = None


# ---------------------------------------------------------------------------------------------
# Collecting raw answers from the model (the only part that needs a network and a key)
# ---------------------------------------------------------------------------------------------


async def collect(settings: Settings, papers: dict, ids: list[str], concurrency: int) -> tuple[list[RawResult], float]:
    """Ask the model about each paper concurrently. Returns the raw results and the wall-clock seconds for the whole stage."""
    semaphore = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
        provider = OpenWeightLLMProvider(client, settings)

        async def one(paper_id: str) -> RawResult:
            paper = papers[paper_id]
            async with semaphore:
                started = time.perf_counter()
                try:
                    answer = await provider.generate(system=SYSTEM_PROMPT, user=build_user_prompt(paper), schema=EVIDENCE_JSON_SCHEMA)
                except LLMError as exc:
                    return RawResult(paper_id, None, exc.kind, latency_ms=(time.perf_counter() - started) * 1000)
                return RawResult(paper_id, answer.text, None, answer.model, answer.prompt_tokens, answer.completion_tokens, (time.perf_counter() - started) * 1000)

        started = time.perf_counter()
        results = await asyncio.gather(*(one(i) for i in ids))
        return list(results), time.perf_counter() - started


def save_run(results: list[RawResult], settings: Settings, gold_file: str, wall_seconds: float, concurrency: int) -> Path:
    RUNS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    slug = "".join(c if c.isalnum() else "-" for c in (settings.llm_model or "model"))
    path = RUNS_DIR / f"{stamp}_{slug}.jsonl"
    meta = {"_meta": {"model": settings.llm_model, "response_format": settings.llm_response_format, "reasoning_effort": settings.llm_reasoning_effort,
                      "gold": gold_file, "concurrency": concurrency, "wall_seconds": wall_seconds, "recorded_at": stamp}}  # no endpoint, no key
    path.write_text("\n".join([json.dumps(meta)] + [json.dumps(asdict(r)) for r in results]) + "\n", encoding="utf-8")
    return path


def load_run(path: Path) -> tuple[dict, list[RawResult]]:
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return lines[0]["_meta"], [RawResult(**entry) for entry in lines[1:]]


# ---------------------------------------------------------------------------------------------
# Grading (pure, offline, deterministic)
# ---------------------------------------------------------------------------------------------

MODEL_FIELD_FOR = {"study_design": "study_design", "population": "population", "intervention": "intervention", "comparator": "comparator",
                   "outcomes": "outcomes", "limitations_stated": "limitations", "participants": "sample_size", "studies": "sample_size"}


def _claimed(payload: dict, gold_field: str) -> bool:
    """Did the raw model answer assert a value for this gold field?"""
    entry = payload.get(MODEL_FIELD_FOR[gold_field])
    if gold_field in ("participants", "studies"):
        return isinstance(entry, dict) and entry.get(gold_field) is not None
    return entry is not None


def grade(gold: list[dict], papers: dict, raws: list[RawResult], model_name: str = "llm") -> dict:
    rules = RuleBasedEvidenceExtractor()
    by_id = {r.id: r for r in raws}
    per_system = {s: {f: {} for f in FIELDS} for s in SYSTEMS}
    stat_found = {s: 0 for s in SYSTEMS}
    stat_expected = 0
    problems: list[dict] = []
    failures: list[dict] = []
    reasons: dict[str, int] = {}
    returned = accepted = 0
    unsupported_claims = blocked = 0  # the model claimed something the paper does not state / the verifier stopped it
    leaked: list[str] = []

    for g in gold:
        paper = papers[g["id"]]
        base = rules.extract_sync(paper)
        raw = by_id.get(g["id"])
        llm: Evidence | None = None
        payload: dict = {}
        if raw is None or raw.text is None:
            failures.append({"id": g["id"], "kind": raw.error if raw else "missing from the run"})
        else:
            try:
                payload = parse_json_object(raw.text)
                llm, report = ground(paper, payload, f"llm:{model_name}")
                returned += len(report.returned)
                accepted += len(report.accepted)
                for field, why in report.rejected:
                    reasons[why] = reasons.get(why, 0) + 1
            except LLMError:
                failures.append({"id": g["id"], "kind": "bad_response"})

        empty = Evidence(paper_id=paper.id, extractor="llm-failed", abstract_status=base.abstract_status)
        llm_only = llm or empty
        hybrid = merge_llm_evidence(base, llm)[0] if llm else base
        evidence = {"rule-based": base, "llm-only": llm_only, "hybrid": hybrid}

        for system, ev in evidence.items():
            scored = base_eval.score_paper(g, ev)
            for field, outcome in scored.items():
                per_system[system][field][outcome] = per_system[system][field].get(outcome, 0) + 1
                if system != "rule-based" and outcome in ("wrong", "fabricated"):
                    problems.append({"system": system, "id": g["id"], "field": field, "outcome": outcome})
            hit, expect = base_eval.statistics_recall(g, ev)
            stat_found[system] += hit
        stat_expected += base_eval.statistics_recall(g, base)[1]

        # hallucination bookkeeping: claims on fields whose expected value is null
        for field in MODEL_FIELD_FOR:
            if field == "limitations_stated":
                expected_null = not g["limitations_stated"]
            else:
                expected_null = g[field] is None
            if payload and expected_null and _claimed(payload, field):
                unsupported_claims += 1
                model_field = MODEL_FIELD_FOR[field]
                if llm is not None and model_field in llm.llm_fields:
                    leaked.append(f"{g['id']}:{field}")
                else:
                    blocked += 1

    latencies = sorted(r.latency_ms for r in raws if r.latency_ms is not None and r.text is not None)
    return {
        "papers": len(gold),
        "per_system": per_system,
        "statistics": {"expected": stat_expected, "found": stat_found},
        "problems": problems,
        "model_failures": failures,
        "verification": {"fields_returned": returned, "fields_accepted": accepted, "rejected_by_reason": reasons,
                         "unsupported_claims": unsupported_claims, "blocked": blocked, "leaked": leaked},
        "latency_ms": {"n": len(latencies), "mean": statistics.mean(latencies), "median": statistics.median(latencies),
                       "p95": latencies[int(0.95 * (len(latencies) - 1))], "max": latencies[-1]} if latencies else None,
        "tokens": {"prompt": sum(r.prompt_tokens or 0 for r in raws), "completion": sum(r.completion_tokens or 0 for r in raws)},
    }


def _cell(counts: dict) -> str:
    total = sum(counts.values())
    ok = counts.get("correct", 0) + counts.get("correct-null", 0)
    extra = "".join(f" / {counts[k]} {k}" for k in ("wrong", "fabricated") if counts.get(k))
    return f"{ok}/{total}{extra}"


def render(result: dict, meta: dict | None = None, wall_seconds: float | None = None) -> str:
    lines = []
    if meta:
        lines += [f"Model: `{meta.get('model')}` | response format: {meta.get('response_format')} | reasoning effort: {meta.get('reasoning_effort') or 'default'} | recorded {meta.get('recorded_at')}", ""]
    lines += [f"{result['papers']} hand-read papers. Cells are 'correct / total' with wrong / fabricated counts added when non-zero.", "",
              "| Field | rule-based | llm-only (verified) | hybrid |", "|---|---|---|---|"]
    totals = {s: [0, 0] for s in SYSTEMS}
    for field in FIELDS:
        cells = []
        for s in SYSTEMS:
            counts = result["per_system"][s][field]
            cells.append(_cell(counts))
            totals[s][0] += counts.get("correct", 0) + counts.get("correct-null", 0)
            totals[s][1] += sum(counts.values())
        lines.append(f"| {field} | " + " | ".join(cells) + " |")
    st = result["statistics"]
    lines.append("| statistics (recall) | " + " | ".join(f"{st['found'][s]}/{st['expected']}" for s in SYSTEMS) + " |")
    lines.append("| **all fields** | " + " | ".join(f"**{ok}/{n} ({ok / n:.0%})**" for ok, n in totals.values()) + " |")

    v = result["verification"]
    lines += ["", "### Hallucination and grounding",
              f"* The model returned {v['fields_returned']} field values; **{v['fields_accepted']} passed verification**, {v['fields_returned'] - v['fields_accepted']} were rejected.",
              f"* Claims on fields whose expected value is null (the paper does not state it): **{v['unsupported_claims']}**; blocked by verification: **{v['blocked']}**; "
              f"**leaked into evidence: {len(v['leaked'])}** {v['leaked'] if v['leaked'] else ''}"]
    if v["rejected_by_reason"]:
        lines += ["* Why values were rejected:"] + [f"    * {count} x {why}" for why, count in sorted(v["rejected_by_reason"].items(), key=lambda kv: -kv[1])]
    if result["model_failures"]:
        lines.append(f"* Model calls that failed or returned unusable output: {result['model_failures']}")
    bad = [p for p in result["problems"]]
    if bad:
        lines += ["", "### Wrong or fabricated values after verification (model-based systems)"] + [f"* {p['system']}: `{p['id']}` {p['field']} is {p['outcome']}" for p in bad]

    lat = result["latency_ms"]
    lines += ["", "### Latency and size"]
    if lat:
        lines.append(f"* Per paper (one model request): mean {lat['mean']:.0f} ms, median {lat['median']:.0f}, p95 {lat['p95']:.0f}, max {lat['max']:.0f} (n={lat['n']})")
    if wall_seconds is not None:
        lines.append(f"* Whole stage for {result['papers']} papers, run concurrently: {wall_seconds:.2f} s")
    lines.append(f"* Tokens: {result['tokens']['prompt']} prompt, {result['tokens']['completion']} completion")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gold", default="evidence_llm_holdout.json")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--replay", type=Path, help="re-grade a saved run (no network, no key)")
    parser.add_argument("--write", action="store_true", help="write evaluation/LLM_EVIDENCE_RESULTS.md")
    args = parser.parse_args()

    papers = base_eval.load_papers()
    gold = json.loads((HERE / args.gold).read_text(encoding="utf-8"))["papers"]
    ids = [g["id"] for g in gold]

    if args.replay:
        meta, raws = load_run(args.replay)
        wall = meta.get("wall_seconds")
    else:
        settings = Settings()  # NCBI_EMAIL is required by Settings; set it to anything for this script
        if not (settings.llm_base_url and settings.llm_model):
            print("No language model is configured. Set LLM_BASE_URL and LLM_MODEL (and LLM_API_KEY if the host needs one) in the "
                  "environment or backend/.env, then run again. Nothing was called.", file=sys.stderr)
            return 2
        raws, wall = asyncio.run(collect(settings, papers, ids, args.concurrency))
        meta = {"model": settings.llm_model, "response_format": settings.llm_response_format, "reasoning_effort": settings.llm_reasoning_effort,
                "recorded_at": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")}
        print("raw answers saved to", save_run(raws, settings, args.gold, wall, args.concurrency))

    result = grade(gold, papers, raws, meta.get("model") or "llm")
    report = render(result, meta, wall)
    print("\n" + report)
    if args.write:
        out = HERE / "LLM_EVIDENCE_RESULTS.md"
        out.write_text("# Language-model evidence extraction results (generated by run_llm_evidence_eval.py)\n\n" + report + "\n", encoding="utf-8")
        print("\nwrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
