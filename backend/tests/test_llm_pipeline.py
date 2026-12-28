"""The language model inside the research pipeline.

Orchestrator tests use a FakeLLM (canned answers); the API tests mock the model's HTTP endpoint with respx, so the real
provider, extractor, grounding and merge all run. Nothing here ever calls a real model.
"""

import asyncio
import json
import time

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.llm.base import LLMError
from app.main import create_app
from app.providers.crossref import WORKS_URL
from app.providers.pubmed import EFETCH_URL, ESEARCH_URL
from app.schemas.evidence import Evidence, FieldStatus
from app.schemas.paper import Paper
from app.services.evidence import RuleBasedEvidenceExtractor
from app.services.evidence.llm_extractor import LLMEvidenceExtractor
from app.services.orchestrator import ResearchOrchestrator
from tests.conftest import FIXTURES
from tests.test_evidence_extractor import assert_traceable
from tests.test_llm_extractor import FakeLLM

QUESTION = "What is the effectiveness of exercise therapy for chronic low back pain?"
RANKED_PMIDS = ["42602955", "42806217", "42813137", "39306741", "42802597"]
SECRET = "sk-pipeline-secret-999"
LLM_BASE = "https://llm.example.test/v1"
LLM_URL = f"{LLM_BASE}/chat/completions"

SPARSE = "We evaluated yoga in 40 adults. Pain fell."  # the rules find no intervention here; a model can fill it
FILL = {"intervention": {"value": "yoga", "quote": "We evaluated yoga in 40 adults."}}


def paper(pid, abstract=SPARSE, title="Yoga for back pain", doi=None) -> Paper:
    source, source_id = pid.split(":", 1)
    return Paper(id=pid, title=title, authors=[], abstract=abstract, doi=doi, source=source, source_id=source_id)


def orchestrator(providers, llm, *, top_n=5, budget=None) -> ResearchOrchestrator:
    return ResearchOrchestrator(
        providers,
        evidence_extractor=RuleBasedEvidenceExtractor(),
        llm_extractor=LLMEvidenceExtractor(llm) if llm is not None else None,
        evidence_llm_top_n=top_n,
        llm_time_budget=budget,
    )


def titled_papers(count, abstract=SPARSE):
    """Papers whose ranking order is deterministic: p1 matches the question best, p2 next, ..."""
    return [paper(f"pubmed:{n}", abstract, title="yoga back pain " + "extra " * (10 - n) if n < 5 else "unrelated cats") for n in range(1, count + 1)]


# --- 11. the top-N limit -----------------------------------------------------------------------------------------


async def test_only_the_top_n_ranked_papers_are_sent_to_the_model(fake_provider):
    llm = FakeLLM(FILL)
    papers = [paper(f"pubmed:{n}", title=t) for n, t in enumerate(["Cats", "Yoga for back pain", "Yoga", "Back pain yoga trial", "Dogs"], 1)]

    result = await orchestrator([fake_provider("pubmed", papers)], llm, top_n=2).research("yoga for back pain")

    assert len(llm.calls) == 2
    sent_titles = {call["user"].split("TITLE:\n")[1].split("\n\nABSTRACT")[0] for call in llm.calls}
    assert sent_titles == {p.title for p in result.papers[:2]}  # exactly the two best-ranked papers
    boosted = [pid for pid, ev in result.evidence.items() if ev.llm_fields]
    assert boosted == [p.id for p in result.papers[:2]]
    assert result.provider_status["llm"].paper_count == 2


async def test_papers_without_an_abstract_do_not_use_up_the_limit(fake_provider):
    llm = FakeLLM(FILL)
    papers = [paper("pubmed:1", abstract=None, title="Yoga back pain best match"), paper("pubmed:2", title="Yoga back pain"), paper("pubmed:3", title="Back pain"),
              paper("pubmed:4", title="Cats")]

    result = await orchestrator([fake_provider("pubmed", papers)], llm, top_n=2).research("yoga for back pain")

    assert len(llm.calls) == 2  # two papers WITH abstracts, even though the best-ranked paper has none
    assert result.evidence["pubmed:1"].llm_fields == [] and result.evidence["pubmed:1"].abstract_status == "missing"


@pytest.mark.parametrize("top_n", [0])
async def test_top_n_zero_means_the_model_is_never_called_and_no_status_is_reported(fake_provider, top_n):
    llm = FakeLLM(FILL)
    result = await orchestrator([fake_provider("pubmed", titled_papers(3))], llm, top_n=top_n).research("yoga back pain")

    assert llm.calls == [] and "llm" not in result.provider_status
    assert all(ev.llm_fields == [] for ev in result.evidence.values())


async def test_a_limit_larger_than_the_result_set_sends_everything_once(fake_provider):
    llm = FakeLLM(FILL)
    await orchestrator([fake_provider("pubmed", titled_papers(3))], llm, top_n=50).research("yoga back pain")
    assert len(llm.calls) == 3


async def test_without_a_model_the_response_is_exactly_the_rule_based_one(fake_provider):
    result = await orchestrator([fake_provider("pubmed", titled_papers(3))], None).research("yoga back pain")

    assert "llm" not in result.provider_status
    assert {ev.extractor for ev in result.evidence.values()} == {"rule-based-v1"} and all(not ev.llm_fields for ev in result.evidence.values())


async def test_no_papers_with_abstracts_means_no_model_call_and_no_status(fake_provider):
    llm = FakeLLM(FILL)
    result = await orchestrator([fake_provider("pubmed", [paper("pubmed:1", abstract=None)])], llm).research("yoga back pain")
    assert llm.calls == [] and "llm" not in result.provider_status


# --- success: model answers fill gaps, stay linked to the paper -----------------------------------------------------------


async def test_a_verified_model_answer_fills_a_gap_and_is_recorded_as_model_derived(fake_provider):
    p = paper("pubmed:12", title="Yoga back pain")
    result = await orchestrator([fake_provider("pubmed", [p])], FakeLLM(FILL)).research("yoga back pain")

    ev = result.evidence["pubmed:12"]
    assert ev.paper_id == "pubmed:12"  # 9. linked to its paper
    assert ev.intervention.value == "yoga" and ev.llm_fields == ["intervention"]
    assert ev.extractor == "rule-based-v1+llm:fake-open-model"
    assert ev.sample_size.participants == 40  # the rules' own value is untouched
    assert_traceable(p, ev)
    assert result.provider_status["llm"].model_dump() == {"status": "ok", "paper_count": 1, "error": None}


async def test_a_hallucinating_model_changes_nothing_but_is_not_called_a_failure(fake_provider):
    lies = {"sample_size": {"participants": 999, "studies": None, "quote": "yoga in 40 adults"}, "intervention": {"value": "tai chi", "quote": "We evaluated yoga in 40 adults."},
            "study_design": {"value": "randomized controlled trial", "quote": "Pain fell."}}
    p = paper("pubmed:1")
    baseline = RuleBasedEvidenceExtractor().extract_sync(p)

    result = await orchestrator([fake_provider("pubmed", [p])], FakeLLM(lies)).research("yoga back pain")

    assert result.evidence["pubmed:1"] == baseline  # not one fabricated value got in
    assert result.provider_status["llm"].status == "ok"  # the request itself worked; its answers just failed verification


async def test_model_output_for_a_field_the_text_never_states_stays_unavailable(fake_provider):
    """10. Missing evidence stays missing, even when the model offers a plausible answer."""
    p = paper("pubmed:1", abstract="Pain fell after the program.")
    plausible = {"sample_size": {"participants": 60, "studies": None, "quote": "Pain fell after the program."},
                 "comparator": {"value": "usual care", "quote": "Pain fell after the program."},
                 "study_design": {"value": "randomized controlled trial", "quote": "Pain fell after the program."}}

    result = await orchestrator([fake_provider("pubmed", [p])], FakeLLM(plausible)).research("pain program")

    ev = result.evidence["pubmed:1"]
    assert ev.sample_size.status is ev.comparator.status is ev.study_design.status is FieldStatus.UNAVAILABLE
    assert ev.sample_size.participants is None and ev.comparator.value is None


# --- 5, 6, 7, 8: the model fails, retrieval and rule-based evidence survive -------------------------------------------------


@pytest.mark.parametrize("kind", ["timeout", "rate_limited", "unavailable", "auth", "bad_request", "bad_response"])
async def test_every_model_failure_keeps_papers_and_rule_based_evidence_and_is_reported(fake_provider, kind):
    papers = titled_papers(3)
    result = await orchestrator([fake_provider("pubmed", papers)], FakeLLM(error=LLMError(kind, "internal detail"))).research("yoga back pain")

    assert len(result.papers) == 3 and result.provider_status["pubmed"].status == "ok"  # retrieval untouched
    status = result.provider_status["llm"]
    assert status.status == "error" and status.paper_count == 0
    assert f"{kind} x3" in status.error and "3 of 3 papers failed" in status.error and "rule-based evidence kept" in status.error
    assert "internal detail" not in status.error
    assert {ev.extractor for ev in result.evidence.values()} == {"rule-based-v1"}  # real, traceable rule-based evidence, no fake model evidence
    assert all(ev.llm_fields == [] for ev in result.evidence.values())


@pytest.mark.parametrize("text", ["I cannot do that.", '{"study_design": ', "[]", ""])
async def test_malformed_model_output_never_crashes_the_request(fake_provider, text):
    result = await orchestrator([fake_provider("pubmed", titled_papers(2))], FakeLLM(text)).research("yoga back pain")

    assert len(result.papers) == 2 and len(result.evidence) == 2
    assert result.provider_status["llm"].status == "error" and "bad_response x2" in result.provider_status["llm"].error


async def test_a_partly_failing_model_still_counts_as_working_and_lists_the_failures(fake_provider):
    class Flaky(FakeLLM):
        async def generate(self, **kwargs):
            if len(self.calls) == 1:
                self.calls.append(kwargs)
                raise LLMError("rate_limited", "x")
            return await super().generate(**kwargs)

    result = await orchestrator([fake_provider("pubmed", titled_papers(3))], Flaky(FILL)).research("yoga back pain")

    status = result.provider_status["llm"]
    assert (status.status, status.paper_count) == ("ok", 2)
    assert "1 of 3 papers failed" in status.error and "rate_limited x1" in status.error


async def test_an_unexpected_exception_is_contained_and_its_detail_is_not_leaked(fake_provider):
    result = await orchestrator([fake_provider("pubmed", titled_papers(2))], FakeLLM(error=RuntimeError(f"boom {SECRET}"))).research("yoga back pain")

    status = result.provider_status["llm"]
    assert status.status == "error" and "unexpected error x2" in status.error and SECRET not in json.dumps(result.model_dump(mode="json"))


class _SlowLLM(FakeLLM):
    """A model that never answers in time."""

    async def generate(self, **kwargs):
        await asyncio.sleep(30)
        return await super().generate(**kwargs)


async def test_a_slow_model_is_cut_off_by_the_stage_budget_and_rule_based_evidence_remains(fake_provider):
    start = time.perf_counter()
    result = await orchestrator([fake_provider("pubmed", titled_papers(3))], _SlowLLM(FILL), budget=0.2).research("yoga back pain")

    assert time.perf_counter() - start < 2
    assert result.provider_status["llm"].status == "error" and "timeout x3" in result.provider_status["llm"].error
    assert len(result.evidence) == 3 and all(not ev.llm_fields for ev in result.evidence.values())


async def test_model_requests_run_concurrently(fake_provider):
    class Delayed(FakeLLM):
        async def generate(self, **kwargs):
            await asyncio.sleep(0.25)
            return await super().generate(**kwargs)

    start = time.perf_counter()
    await orchestrator([fake_provider("pubmed", titled_papers(4))], Delayed(FILL), top_n=4).research("yoga back pain")
    assert time.perf_counter() - start < 0.7  # four sequential 0.25 s requests would need 1.0 s


async def test_model_evidence_filed_under_the_wrong_paper_is_discarded(fake_provider):
    class WrongId(LLMEvidenceExtractor):
        async def extract(self, paper):
            real = await super().extract(paper)
            return real.model_copy(update={"paper_id": "pubmed:999999"})

    orch = ResearchOrchestrator([fake_provider("pubmed", titled_papers(2))], evidence_extractor=RuleBasedEvidenceExtractor(),
                                llm_extractor=WrongId(FakeLLM(FILL)), evidence_llm_top_n=5)
    result = await orch.research("yoga back pain")

    assert "mismatched paper id x2" in result.provider_status["llm"].error
    assert all(key == ev.paper_id and not ev.llm_fields for key, ev in result.evidence.items())


# --- 12. end to end through the API: real providers, real LLM provider over (mocked) HTTP ---------------------------------


@pytest.fixture
def crossref_json() -> dict:
    return json.loads((FIXTURES / "crossref_sample.json").read_text(encoding="utf-8"))


def esearch_body(ids):
    return {"esearchresult": {"count": str(len(ids)), "idlist": ids}}


def chat(content) -> httpx.Response:
    return httpx.Response(200, json={"model": "served-model", "choices": [{"message": {"content": content if isinstance(content, str) else json.dumps(content)}, "finish_reason": "stop"}],
                                     "usage": {"prompt_tokens": 500, "completion_tokens": 80}})


def api(settings, **overrides) -> TestClient:
    update = {"ncbi_api_key": SecretStr("test-key"), "crossref_mailto": "ops@example.org", "llm_base_url": LLM_BASE, "llm_model": "test-open-model",
              "llm_api_key": SecretStr(SECRET), "evidence_llm_top_n": 3,
              "synthesis_top_k": 0,  # these tests count EXTRACTION requests; synthesis is tested in test_synthesis_pipeline.py
              **overrides}
    return TestClient(create_app(settings.model_copy(update=update)))


def mock_retrieval(efetch_xml, crossref_json):
    respx.get(ESEARCH_URL).respond(json=esearch_body(RANKED_PMIDS))
    respx.get(EFETCH_URL).respond(content=efetch_xml)
    respx.get(WORKS_URL).respond(json=crossref_json)


def last_sentence_of(request: httpx.Request) -> str:
    """A faithful model: quote the last sentence of the abstract it was shown."""
    user = json.loads(request.content)["messages"][1]["content"]
    abstract = user.split("ABSTRACT:\n", 1)[1]
    return abstract.rstrip().split(". ")[-1].strip()


@respx.mock
def test_post_research_with_a_mocked_model_runs_the_full_pipeline(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    route = respx.post(LLM_URL).mock(side_effect=lambda request: chat({"findings": [{"quote": last_sentence_of(request), "kind": "conclusion"}]}))

    with api(settings) as client:
        response = client.post("/research", json={"question": QUESTION})

    assert response.status_code == 200
    body = response.json()
    papers = [Paper(**p) for p in body["papers"]]
    evidence = {k: Evidence.model_validate(v) for k, v in body["evidence"].items()}

    assert route.call_count == 3  # top_n = 3: not one request per paper
    assert body["provider_status"]["llm"] == {"status": "ok", "paper_count": 3, "error": None}
    assert {k: v["status"] for k, v in body["provider_status"].items() if k != "llm"} == {"pubmed": "ok", "crossref": "ok"}
    assert list(evidence) == [p.id for p in papers] and all(k == e.paper_id for k, e in evidence.items())
    for p in papers:
        assert_traceable(p, evidence[p.id])
    assert SECRET not in response.text and "test-key" not in response.text
    request = route.calls.last.request
    assert request.headers["authorization"] == f"Bearer {SECRET}"
    assert json.loads(request.content)["model"] == "test-open-model"


@respx.mock
def test_only_papers_with_abstracts_reach_the_model_over_the_api(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    seen = []
    respx.post(LLM_URL).mock(side_effect=lambda request: (seen.append(json.loads(request.content)["messages"][1]["content"]), chat({}))[1])

    with api(settings, evidence_llm_top_n=50) as client:
        body = client.post("/research", json={"question": QUESTION}).json()

    with_abstract = [k for k, e in body["evidence"].items() if e["abstract_status"] == "present"]
    assert len(seen) == len(with_abstract) and 0 < len(seen) < len(body["evidence"])  # papers with no abstract were never sent


@respx.mock
def test_a_failing_model_endpoint_still_returns_papers_and_evidence_with_status_200(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    respx.post(LLM_URL).respond(503, json={"error": f"down {SECRET}"})

    with api(settings) as client:
        response = client.post("/research", json={"question": QUESTION})

    body = response.json()
    assert response.status_code == 200  # an LLM outage never becomes a retrieval error
    assert len(body["papers"]) == 11 and len(body["evidence"]) == 11
    assert body["provider_status"]["llm"]["status"] == "error" and "unavailable x3" in body["provider_status"]["llm"]["error"]
    assert {e["extractor"] for e in body["evidence"].values()} == {"rule-based-v1"}
    assert SECRET not in response.text


@respx.mock
@pytest.mark.parametrize("effect", [httpx.ReadTimeout("slow"), httpx.Response(429), httpx.Response(401), httpx.Response(200, content=b"<html>proxy</html>")])
def test_each_kind_of_model_failure_degrades_gracefully_over_the_api(settings, efetch_xml, crossref_json, effect):
    mock_retrieval(efetch_xml, crossref_json)
    respx.post(LLM_URL).mock(side_effect=effect)

    with api(settings, evidence_llm_top_n=2) as client:
        response = client.post("/research", json={"question": QUESTION})

    assert response.status_code == 200 and len(response.json()["papers"]) == 11
    assert response.json()["provider_status"]["llm"]["status"] == "error"


@respx.mock
def test_a_hallucinating_model_over_the_api_adds_no_unsupported_evidence(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    lies = {"sample_size": {"participants": 99999, "studies": None, "quote": "99999 participants were enrolled"},
            "intervention": {"value": "a drug the paper never mentions", "quote": "patients received the drug"},
            "findings": [{"quote": "The treatment cured everyone.", "kind": "result"}]}
    respx.post(LLM_URL).mock(side_effect=lambda request: chat(lies))

    with api(settings) as client:
        body = client.post("/research", json={"question": QUESTION}).json()

    assert all(not e["llm_fields"] for e in body["evidence"].values())
    assert "99999" not in json.dumps(body["evidence"])
    assert {e["extractor"] for e in body["evidence"].values()} == {"rule-based-v1"}


@respx.mock
def test_when_the_model_is_not_configured_the_api_behaves_exactly_as_before(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    llm_route = respx.post(LLM_URL).respond(500)

    with api(settings, llm_base_url=None, llm_model=None, llm_api_key=None) as client:
        body = client.post("/research", json={"question": QUESTION}).json()

    assert not llm_route.called and "llm" not in body["provider_status"]
    assert {e["extractor"] for e in body["evidence"].values()} == {"rule-based-v1"}


@respx.mock
def test_top_n_zero_disables_the_model_over_the_api(settings, efetch_xml, crossref_json):
    mock_retrieval(efetch_xml, crossref_json)
    llm_route = respx.post(LLM_URL).respond(500)

    with api(settings, evidence_llm_top_n=0) as client:
        body = client.post("/research", json={"question": QUESTION}).json()

    assert not llm_route.called and "llm" not in body["provider_status"]


@respx.mock
def test_when_retrieval_fails_completely_the_model_is_never_called_and_the_status_is_502(settings):
    respx.get(ESEARCH_URL).respond(503)
    respx.get(WORKS_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    llm_route = respx.post(LLM_URL).respond(200)

    with api(settings) as client:
        response = client.post("/research", json={"question": QUESTION})

    assert response.status_code == 502 and not llm_route.called
    assert "llm" not in response.json()["provider_status"] and response.json()["evidence"] == {}


def test_a_failing_model_status_alone_never_turns_a_successful_search_into_a_502(settings, fake_provider):
    """Directly at the API layer: retrieval ok + model error -> 200, and all-retrieval-failed -> 502 (the model entry is ignored)."""
    from app.api.research import get_orchestrator

    def call(papers, provider_error=None):
        app = create_app(settings)
        failing_llm = FakeLLM(error=LLMError("timeout", "x"))
        provider = fake_provider("pubmed", papers, error=provider_error)
        app.dependency_overrides[get_orchestrator] = lambda: orchestrator([provider], failing_llm)
        with TestClient(app) as client:
            return client.post("/research", json={"question": "yoga back pain"})

    ok = call(titled_papers(2))
    assert ok.status_code == 200 and ok.json()["provider_status"]["llm"]["status"] == "error"
    assert len(ok.json()["papers"]) == 2 and len(ok.json()["evidence"]) == 2

    from app.providers.base import ProviderError

    down = call([], provider_error=ProviderError("pubmed", "HTTP 503 after retry"))
    assert down.status_code == 502 and "llm" not in down.json()["provider_status"]
