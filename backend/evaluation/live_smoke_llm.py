"""LIVE smoke test of the language-model integration. Run it by hand; it is never part of the test suite.

    python evaluation/live_smoke_llm.py [--runs 2]

Needs a configured model (LLM_BASE_URL, LLM_MODEL, LLM_API_KEY in the environment or backend/.env) and internet access
(it also calls PubMed and Crossref). It prints:

  1. one real model request on a short abstract: latency, token counts, and what survived verification;
  2. the real `POST /research` for two questions with the model OFF and then ON: end-to-end latency, how many papers went to
     the model, which fields the model filled, the status of both model stages, and the cited answer's outcome.

No answers are saved and no secret is printed.
"""

import argparse
import asyncio
import statistics
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.llm.base import LLMError  # noqa: E402
from app.llm.open_weight import OpenWeightLLMProvider  # noqa: E402
from app.main import create_app  # noqa: E402
from app.schemas.paper import Paper  # noqa: E402
from app.services.evidence.llm_extractor import LLMEvidenceExtractor  # noqa: E402

QUESTIONS = ["Is dry needling effective for myofascial trigger point pain?", "Does yoga reduce anxiety in adults?"]
SAMPLE = Paper(
    id="smoke:1",
    title="Yoga for adults with chronic low back pain: a randomized controlled trial",
    authors=[],
    source="smoke",
    source_id="1",
    abstract=(
        "BACKGROUND: Chronic low back pain is common.\n"
        "METHODS: 80 adults with chronic low back pain were randomly allocated to yoga or usual care for 12 weeks. "
        "The primary outcome was pain intensity.\n"
        "RESULTS: Pain fell more with yoga (p = 0.01).\n"
        "CONCLUSION: Yoga was more effective than usual care."
    ),
)


async def single_request(settings: Settings) -> None:
    async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
        extractor = LLMEvidenceExtractor(OpenWeightLLMProvider(client, settings))
        started = time.perf_counter()
        try:
            evidence, report = await extractor.extract_with_report(SAMPLE)
        except LLMError as exc:
            print(f"  model request FAILED: {exc.kind}: {exc.message}")
            return
        elapsed = (time.perf_counter() - started) * 1000
    print(f"  one request: {elapsed:.0f} ms, tokens: {report.prompt_tokens} prompt / {report.completion_tokens} completion")
    print(f"  returned {report.returned}\n  accepted {report.accepted}\n  rejected {report.rejected}\n  ignored keys {report.ignored_keys}")
    print(f"  design={evidence.study_design.value!r} sample={evidence.sample_size.participants} intervention={evidence.intervention.value!r} comparator={evidence.comparator.value!r}")


def research(settings: Settings, question: str) -> tuple[float, dict]:
    with TestClient(create_app(settings)) as client:
        started = time.perf_counter()
        response = client.post("/research", json={"question": question})
        return time.perf_counter() - started, response.json()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=2, help="repetitions per question and per mode")
    args = parser.parse_args()

    settings = Settings()
    if not settings.llm_configured:
        print("No language model is configured (LLM_BASE_URL, LLM_MODEL). Nothing was called.", file=sys.stderr)
        return 2

    print(f"model: {settings.llm_model} | format: {settings.llm_response_format} | extraction top-N: {settings.evidence_llm_top_n} "
          f"| synthesis top-k: {settings.synthesis_top_k} | timeout: {settings.llm_timeout_seconds}s")
    print("\n1. single model request")
    asyncio.run(single_request(settings))

    print("\n2. POST /research, model off vs on (real PubMed + Crossref; first calls include connection setup)")
    off = settings.model_copy(update={"evidence_llm_top_n": 0, "synthesis_top_k": 0})
    for question in QUESTIONS:
        timings = {"off": [], "on": []}
        last_on: dict = {}
        for _ in range(args.runs):
            seconds, _body = research(off, question)
            timings["off"].append(seconds)
            seconds, last_on = research(settings, question)
            timings["on"].append(seconds)
            time.sleep(1.2)  # be polite to the free public APIs
        llm = last_on.get("provider_status", {}).get("llm")
        filled = sorted({f for e in last_on.get("evidence", {}).values() for f in e.get("llm_fields", [])})
        print(f"\n  {question}")
        print(f"    model OFF: {', '.join(f'{t:.2f}s' for t in timings['off'])}  (median {statistics.median(timings['off']):.2f}s)")
        print(f"    model ON : {', '.join(f'{t:.2f}s' for t in timings['on'])}  (median {statistics.median(timings['on']):.2f}s)")
        print(f"    extraction status: {llm}; fields filled by the model: {filled}")
        synthesis = last_on.get("synthesis") or {}
        print(f"    synthesis status: {last_on.get('provider_status', {}).get('synthesis')}; answer: {synthesis.get('status')}, "
              f"{len(synthesis.get('claims', []))} claims kept, {synthesis.get('rejected_claims')} rejected")
    return 0


if __name__ == "__main__":
    sys.exit(main())
