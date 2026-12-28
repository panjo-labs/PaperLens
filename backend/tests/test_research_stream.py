"""POST /research/stream (Server-Sent Events) and the answer cache. Nothing here calls a real API or model."""

import json

import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.main import create_app
from app.providers.crossref import WORKS_URL
from app.providers.pubmed import EFETCH_URL, ESEARCH_URL
from app.services.evidence import RuleBasedEvidenceExtractor
from app.services.orchestrator import ResearchOrchestrator, ResponseCache
from app.services.synthesis import EvidenceSynthesizer
from tests.conftest import FIXTURES
from tests.test_synthesis import GOOD_DIRECT, PAPERS
from tests.test_synthesis_pipeline import LLM_BASE, LLM_URL, QUESTION, RANKED_PMIDS, esearch_body, faithful_synthesis
from tests.test_llm_extractor import FakeLLM


@pytest.fixture
def crossref_json() -> dict:
    return json.loads((FIXTURES / "crossref_sample.json").read_text(encoding="utf-8"))


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def mock_retrieval(efetch_xml, crossref_json):
    respx.get(ESEARCH_URL).respond(json=esearch_body(RANKED_PMIDS))
    respx.get(EFETCH_URL).respond(content=efetch_xml)
    respx.get(WORKS_URL).respond(json=crossref_json)


def client(settings, **overrides) -> TestClient:
    update = {"ncbi_api_key": SecretStr("test-key"), "crossref_mailto": "ops@example.org", "evidence_llm_top_n": 0, **overrides}
    return TestClient(create_app(settings.model_copy(update=update)))


# --- the stream ----------------------------------------------------------------------------------------------------------


@respx.mock
def test_the_stream_sends_papers_then_evidence_then_the_verified_answer_then_everything(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    respx.post(LLM_URL).mock(side_effect=faithful_synthesis)

    with client(settings, llm_base_url=LLM_BASE, llm_model="m") as c:
        response = c.post("/research/stream", json={"question": QUESTION})
        plain = c.post("/research", json={"question": QUESTION}).json()

    assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(response.text)
    assert [name for name, _ in events] == ["papers", "evidence", "synthesis_started", "synthesis", "done"]
    papers, evidence, _, synthesis, done = (data for _, data in events)

    assert set(papers) == {"question", "queries_used", "papers", "provider_status", "all_providers_failed"} and papers["papers"]
    assert set(evidence) == {"evidence", "provider_status", "all_providers_failed"} and evidence["evidence"]
    assert synthesis["synthesis"]["status"] == "answered" and synthesis["synthesis"]["verification"] == "code+model"
    assert {k: v for k, v in done.items() if k != "all_providers_failed"} == plain  # the stream ends with exactly what /research returns
    assert done["all_providers_failed"] is False


@respx.mock
def test_without_a_model_the_stream_has_no_synthesis_events(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    with client(settings) as c:
        events = parse_sse(c.post("/research/stream", json={"question": QUESTION}).text)
    assert [name for name, _ in events] == ["papers", "evidence", "done"] and events[-1][1]["synthesis"] is None


@respx.mock
def test_a_provider_outage_is_flagged_in_the_stream(settings):
    respx.get(ESEARCH_URL).respond(500)
    respx.get(WORKS_URL).respond(500)
    with client(settings) as c:
        events = parse_sse(c.post("/research/stream", json={"question": QUESTION}).text)
    assert events[0][0] == "papers" and events[0][1]["all_providers_failed"] is True and events[-1][1]["all_providers_failed"] is True


def test_an_unsearchable_question_is_a_plain_422_not_a_stream(settings):
    with client(settings) as c:
        response = c.post("/research/stream", json={"question": "What is it?"})
    assert response.status_code == 422 and response.json() == {"detail": "The question contains no searchable terms."}


def test_an_unexpected_failure_mid_stream_ends_with_an_error_event(settings, fake_provider):
    class Broken(ResearchOrchestrator):
        async def _extract_evidence(self, papers):
            raise RuntimeError("secret internal detail")

    app = create_app(settings)
    with TestClient(app) as c:
        app.state.orchestrator = Broken([fake_provider("pubmed", PAPERS)], evidence_extractor=RuleBasedEvidenceExtractor())
        response = c.post("/research/stream", json={"question": "yoga back pain"})

    events = parse_sse(response.text)
    assert [name for name, _ in events] == ["papers", "error"]
    assert "secret" not in response.text and events[-1][1]["detail"].startswith("An unexpected error")


# --- the cache -----------------------------------------------------------------------------------------------------------


async def test_the_same_question_again_is_answered_from_the_cache_without_searching_or_asking_the_model(fake_provider):
    provider = fake_provider("pubmed", PAPERS)
    llm = FakeLLM({"claims": [GOOD_DIRECT]})
    orch = ResearchOrchestrator([provider], evidence_extractor=RuleBasedEvidenceExtractor(), synthesizer=EvidenceSynthesizer(llm),
                                cache=ResponseCache(ttl_seconds=60))

    first = await orch.research("Yoga for back pain?")
    again = await orch.research("  yoga   FOR back pain?  ")  # the same question, typed differently

    assert again == first and len(provider.queries) == 1 and len(llm.calls) == 1
    stages = [stage async for stage, _ in orch.stages(orch.prepare("yoga for back pain?"))]
    assert stages == ["papers", "evidence", "synthesis", "done"]


async def test_failures_are_not_cached(fake_provider):
    from app.llm.base import LLMError

    provider = fake_provider("pubmed", PAPERS)
    llm = FakeLLM(error=LLMError("rate_limited", "slow down"))
    orch = ResearchOrchestrator([provider], evidence_extractor=RuleBasedEvidenceExtractor(), synthesizer=EvidenceSynthesizer(llm),
                                cache=ResponseCache(ttl_seconds=60))

    await orch.research("yoga back pain")
    await orch.research("yoga back pain")
    assert len(provider.queries) == 2  # a rate-limited answer is retried next time, not remembered


def test_the_cache_expires_and_forgets_the_least_recently_used(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("app.services.orchestrator.time.monotonic", lambda: clock[0])
    cache = ResponseCache(ttl_seconds=10, max_entries=2)
    cache.put("a", "A"), cache.put("b", "B")
    assert cache.get("a") == "A"
    cache.put("c", "C")  # "b" was used least recently
    assert cache.get("b") is None and cache.get("c") == "C"
    clock[0] += 11
    assert cache.get("a") is None  # expired


def test_the_app_turns_the_cache_on_by_default_and_off_with_zero(settings):
    on = settings.model_copy(update={"research_cache_ttl_seconds": 3600})
    with TestClient(create_app(on)) as c:
        assert c.app.state.orchestrator._cache is not None
    with TestClient(create_app(settings)) as c:  # the shared test settings use 0
        assert c.app.state.orchestrator._cache is None
