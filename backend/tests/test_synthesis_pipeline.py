"""Cited synthesis inside the research pipeline.

Orchestrator tests use a FakeLLM; the API tests mock the model's HTTP endpoint with respx, so the real provider,
synthesizer and citation checks all run. Nothing here ever calls a real model.
"""

import asyncio
import json
import re

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.llm.base import LLMError
from app.main import create_app
from app.providers.crossref import WORKS_URL
from app.providers.pubmed import EFETCH_URL, ESEARCH_URL
from app.schemas.synthesis import Synthesis
from app.services.evidence import RuleBasedEvidenceExtractor
from app.services.orchestrator import ResearchOrchestrator
from app.services.synthesis import UNAVAILABLE_REASONS as _UNAVAILABLE
from app.services.synthesis import EvidenceSynthesizer
from tests.conftest import FIXTURES
from tests.test_llm_extractor import FakeLLM
from tests.test_synthesis import GOOD_DIRECT, GOOD_SYNTHESIS, PAPERS

QUESTION = "What is the effectiveness of exercise therapy for chronic low back pain?"
RANKED_PMIDS = ["42602955", "42806217", "42813137", "39306741", "42802597"]
SECRET = "sk-synthesis-secret-777"
LLM_BASE = "https://llm.example.test/v1"
LLM_URL = f"{LLM_BASE}/chat/completions"


def orchestrator(providers, llm, *, top_k=8, budget=None) -> ResearchOrchestrator:
    return ResearchOrchestrator(
        providers,
        evidence_extractor=RuleBasedEvidenceExtractor(),
        synthesizer=EvidenceSynthesizer(llm, top_k=top_k) if llm is not None else None,
        synthesis_time_budget=budget,
    )


class SlowLLM(FakeLLM):
    async def generate(self, **kwargs):
        await asyncio.sleep(5)
        return await super().generate(**kwargs)


class BuggyLLM(FakeLLM):
    async def generate(self, **kwargs):
        raise RuntimeError(f"internal detail {SECRET}")


# --- orchestrator -------------------------------------------------------------------------------------------------


async def test_the_answer_is_added_without_changing_papers_or_evidence(fake_provider):
    providers = [fake_provider("pubmed", PAPERS)]
    without = await orchestrator(providers, None).research("yoga back pain")
    llm = FakeLLM({"insufficient_evidence": False, "claims": [GOOD_DIRECT, GOOD_SYNTHESIS]})
    result = await orchestrator(providers, llm).research("yoga back pain")

    assert len(llm.calls) == 1  # one request per question, not per paper
    assert result.synthesis.status == "answered" and len(result.synthesis.claims) == 2
    # The third paper ("Pilates at work") does not mention most of the question's key terms, so it is not sent to the model.
    assert result.provider_status["synthesis"].model_dump() == {"status": "ok", "paper_count": 2, "error": None}
    assert result.papers == without.papers and result.evidence == without.evidence
    assert without.synthesis is None and "synthesis" not in without.provider_status


async def test_the_question_sent_is_the_users_original_wording(fake_provider):
    llm = FakeLLM({"claims": []})
    await orchestrator([fake_provider("pubmed", PAPERS)], llm).research("  Does YOGA help back pain?  ")
    assert "QUESTION:\nDoes YOGA help back pain?" in llm.calls[0]["user"]


async def test_every_cited_paper_is_one_of_the_returned_papers(fake_provider):
    llm = FakeLLM({"claims": [GOOD_DIRECT, GOOD_SYNTHESIS]})
    result = await orchestrator([fake_provider("pubmed", PAPERS)], llm).research("yoga back pain")

    returned = {p.id for p in result.papers}
    assert set(result.synthesis.papers_considered) <= returned
    assert all(pid in returned for c in result.synthesis.claims for pid in c.paper_ids)


@pytest.mark.parametrize(
    ("llm", "budget", "kind"),
    [
        (FakeLLM(error=LLMError("rate_limited", "slow down")), None, "rate_limited"),
        (FakeLLM(error=LLMError("timeout", "too slow")), None, "timeout"),
        (FakeLLM("not json"), None, "bad_response"),
        (SlowLLM({"claims": []}), 0.05, "timeout"),
        (BuggyLLM(), None, "unexpected error"),
    ],
)
async def test_a_failing_model_leaves_papers_and_evidence_and_reports_only_the_kind(fake_provider, llm, budget, kind):
    providers = [fake_provider("pubmed", PAPERS)]
    without = await orchestrator(providers, None).research("yoga back pain")
    result = await orchestrator(providers, llm, budget=budget).research("yoga back pain")

    assert result.synthesis.status == "unavailable" and result.synthesis.claims == []  # no claims, never unchecked ones
    assert result.synthesis.reasons[0] == _UNAVAILABLE[kind] and SECRET not in " ".join(result.synthesis.reasons)
    status = result.provider_status["synthesis"]
    assert status.status == "error" and status.error == f"synthesis failed ({kind}); papers and evidence are unaffected"
    assert SECRET not in status.error
    assert result.papers == without.papers and result.evidence == without.evidence
    assert result.provider_status["pubmed"].status == "ok"


async def test_no_retrieved_papers_gives_insufficient_evidence_without_a_request(fake_provider):
    llm = FakeLLM({"claims": [GOOD_DIRECT]})
    result = await orchestrator([fake_provider("pubmed", [])], llm).research("yoga back pain")

    assert llm.calls == []
    assert result.synthesis.status == "insufficient_evidence" and result.synthesis.note == "No papers were found for this question."
    assert result.provider_status["synthesis"].model_dump() == {"status": "ok", "paper_count": 0, "error": None}


# --- over the API, with the real provider and a mocked model endpoint -------------------------------------------------


@pytest.fixture
def crossref_json() -> dict:
    return json.loads((FIXTURES / "crossref_sample.json").read_text(encoding="utf-8"))


def esearch_body(ids):
    return {"esearchresult": {"count": str(len(ids)), "idlist": ids}}


def chat(content) -> httpx.Response:
    return httpx.Response(200, json={"model": "served-model", "choices": [{"message": {"content": json.dumps(content)}, "finish_reason": "stop"}],
                                     "usage": {"prompt_tokens": 900, "completion_tokens": 200}})


def api(settings, **overrides) -> TestClient:
    update = {"ncbi_api_key": SecretStr("test-key"), "crossref_mailto": "ops@example.org", "llm_base_url": LLM_BASE, "llm_model": "test-open-model",
              "llm_api_key": SecretStr(SECRET), "evidence_llm_top_n": 0, **overrides}
    return TestClient(create_app(settings.model_copy(update=update)))


def mock_retrieval(efetch_xml, crossref_json):
    respx.get(ESEARCH_URL).respond(json=esearch_body(RANKED_PMIDS))
    respx.get(EFETCH_URL).respond(content=efetch_xml)
    respx.get(WORKS_URL).respond(json=crossref_json)


_BLOCK = re.compile(r"\[(P\d+)\] TITLE: .*?\nABSTRACT: (.*?)(?=\n\n\[P\d+\] TITLE: |\Z)", re.DOTALL)


def approve_all(request: httpx.Request) -> httpx.Response:
    """A checker that approves every claim it is shown."""
    user = json.loads(request.content)["messages"][1]["content"]
    count = len(re.findall(r"^CLAIM \d+ ", user, re.MULTILINE))
    return chat({"verdicts": [{"id": n, "verdict": "supported", "answers_question": True, "omits_contrary": False, "problem": ""} for n in range(1, count + 1)]})


def faithful_synthesis(request: httpx.Request) -> httpx.Response:
    """A faithful model: one direct claim per paper shown, quoting that paper's first few words, plus one synthesis.
    Verification requests (the second pass) are answered by `approve_all`."""
    if json.loads(request.content)["messages"][0]["content"].startswith("You are a strict fact-checker"):
        return approve_all(request)
    user = json.loads(request.content)["messages"][1]["content"]
    blocks = _BLOCK.findall(user)
    quote = lambda abstract: " ".join(abstract.split()[:6])  # noqa: E731
    claims = [{"text": f"The {nth} paper reports on the question.", "kind": "direct", "citations": [{"paper": label, "quote": quote(a)}]}
              for nth, (label, a) in zip(("first", "second", "third"), blocks[:3])]
    claims.append({"text": "Two papers address the question together.", "kind": "synthesis",
                   "citations": [{"paper": label, "quote": quote(a)} for label, a in blocks[:2]]})
    return chat({"insufficient_evidence": False, "claims": claims})


@respx.mock
def test_post_research_returns_a_checked_cited_answer(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    route = respx.post(LLM_URL).mock(side_effect=faithful_synthesis)

    with api(settings) as client:
        response = client.post("/research", json={"question": QUESTION})

    assert response.status_code == 200 and route.call_count == 2  # one drafting request + one verification request
    body = response.json()
    synthesis = Synthesis.model_validate(body["synthesis"])
    papers = {p["id"]: p for p in body["papers"]}

    assert synthesis.status == "answered" and len(synthesis.claims) == 4 and synthesis.rejected_claims == 0
    assert body["provider_status"]["synthesis"] == {"status": "ok", "paper_count": len(synthesis.papers_considered), "error": None}
    assert "llm" not in body["provider_status"]  # extraction is off in this test
    for claim in synthesis.claims:
        for source in claim.sources:
            text = papers[source.paper_id]["abstract"]  # the cited paper is one of the returned papers ...
            assert text[source.quote.start:source.quote.end] == source.quote.text  # ... and the quote is really in it
    assert all(papers[pid]["abstract"] for pid in synthesis.papers_considered)  # only papers with text were shown

    draft, check = (json.loads(call.request.content) for call in route.calls)
    assert draft["max_tokens"] == settings.synthesis_max_output_tokens  # drafting gets its own, larger output allowance
    assert draft["messages"][0]["content"].startswith("You answer a research question")
    assert check["messages"][0]["content"].startswith("You are a strict fact-checker")  # the second pass ran after it
    assert synthesis.verification == "code+model" and synthesis.reasons  # and the answer says how it was checked
    assert SECRET not in response.text and "test-key" not in response.text


@respx.mock
def test_synthesis_top_k_limits_the_papers_shown(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    route = respx.post(LLM_URL).mock(side_effect=faithful_synthesis)

    with api(settings, synthesis_top_k=2) as client:
        body = client.post("/research", json={"question": QUESTION}).json()

    assert len(body["synthesis"]["papers_considered"]) == 2
    assert "[P3]" not in json.loads(route.calls.last.request.content)["messages"][1]["content"]


@respx.mock
def test_a_failing_model_endpoint_keeps_status_200_with_papers_and_evidence(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    respx.post(LLM_URL).respond(503, json={"error": f"down {SECRET}"})

    with api(settings) as client:
        response = client.post("/research", json={"question": QUESTION})

    body = response.json()
    assert response.status_code == 200 and body["papers"] and body["evidence"]
    assert body["synthesis"]["status"] == "unavailable" and body["synthesis"]["claims"] == []
    assert body["synthesis"]["reasons"][0] == _UNAVAILABLE["unavailable"]
    assert body["provider_status"]["synthesis"] == {"status": "error", "paper_count": 0, "error": "synthesis failed (unavailable); papers and evidence are unaffected"}
    assert SECRET not in response.text


@respx.mock
def test_when_every_provider_fails_the_status_is_still_502_and_no_model_request_is_made(settings):
    respx.get(ESEARCH_URL).respond(500)
    respx.get(WORKS_URL).respond(500)
    route = respx.post(LLM_URL).mock(side_effect=faithful_synthesis)

    with api(settings, retry_backoff_seconds=0) as client:
        response = client.post("/research", json={"question": QUESTION})

    assert response.status_code == 502 and not route.called
    assert response.json()["synthesis"]["status"] == "insufficient_evidence"


@respx.mock
def test_synthesis_top_k_zero_turns_the_stage_off(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    route = respx.post(LLM_URL).mock(side_effect=faithful_synthesis)

    with api(settings, synthesis_top_k=0) as client:
        body = client.post("/research", json={"question": QUESTION}).json()

    assert not route.called and body["synthesis"] is None and "synthesis" not in body["provider_status"]


@respx.mock
def test_extraction_and_synthesis_can_run_together(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)

    def answer(request):
        system = json.loads(request.content)["messages"][0]["content"]
        return faithful_synthesis(request) if system.startswith(("You answer a research question", "You are a strict")) else chat({})

    route = respx.post(LLM_URL).mock(side_effect=answer)
    with api(settings, evidence_llm_top_n=2) as client:
        body = client.post("/research", json={"question": QUESTION}).json()

    assert route.call_count == 4  # 2 extraction requests + 1 synthesis request + 1 verification request
    assert body["provider_status"]["llm"]["status"] == "ok" and body["provider_status"]["synthesis"]["status"] == "ok"
    assert body["synthesis"]["status"] == "answered"


def test_settings_switch_synthesis_on_only_with_a_model_and_a_positive_top_k(settings):
    assert settings.synthesis_enabled is False
    configured = settings.model_copy(update={"llm_base_url": LLM_BASE, "llm_model": "m"})
    assert configured.synthesis_enabled is True and configured.synthesis_top_k == 8
    assert configured.model_copy(update={"synthesis_top_k": 0}).synthesis_enabled is False
    assert configured.model_copy(update={"evidence_llm_top_n": 0}).synthesis_enabled is True  # independent of extraction
