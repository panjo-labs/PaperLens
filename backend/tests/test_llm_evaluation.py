"""The Slice 4 evaluation harness. Every 'model answer' here is SYNTHETIC, written by the tests to prove the grading logic works.

These tests say nothing about how good any real model is: no model was run (see evaluation/README.md).
"""

import json
import sys
from pathlib import Path

import pytest

from tests.conftest import FIXTURES

EVAL_DIR = FIXTURES.parent.parent / "evaluation"
sys.path.insert(0, str(EVAL_DIR))

import run_evidence_eval as base_eval  # noqa: E402
import run_llm_evidence_eval as llm_eval  # noqa: E402
from app.services.evidence.rule_based import RuleBasedEvidenceExtractor  # noqa: E402
from tests.test_llm_extractor import faithful_answer_from  # noqa: E402

GOLD_FILE = "evidence_llm_holdout.json"


@pytest.fixture(scope="module")
def papers():
    return base_eval.load_papers()


@pytest.fixture(scope="module")
def gold():
    return json.loads((EVAL_DIR / GOLD_FILE).read_text(encoding="utf-8"))["papers"]


def raw(paper_id, answer=None, *, error=None, latency=100.0):
    text = None if error else (answer if isinstance(answer, str) else json.dumps(answer))
    return llm_eval.RawResult(paper_id, text, error, "synthetic-model", 500, 80, latency)


def faithful_raws(gold, papers):
    rules = RuleBasedEvidenceExtractor()
    return [raw(g["id"], faithful_answer_from(rules.extract_sync(papers[g["id"]]))) for g in gold]


def test_a_model_that_says_nothing_scores_exactly_like_the_rules_in_the_hybrid(gold, papers):
    silent = [raw(g["id"], {}) for g in gold]
    result = llm_eval.grade(gold, papers, silent)

    assert result["per_system"]["hybrid"] == result["per_system"]["rule-based"]  # nothing filled, nothing changed
    assert result["verification"]["fields_returned"] == 0
    assert result["verification"]["unsupported_claims"] == 0 and result["model_failures"] == []


def test_a_model_that_fails_every_call_leaves_the_hybrid_equal_to_the_rules_and_is_reported(gold, papers):
    broken = [raw(g["id"], error="timeout") for g in gold]
    result = llm_eval.grade(gold, papers, broken)

    assert result["per_system"]["hybrid"] == result["per_system"]["rule-based"]
    assert len(result["model_failures"]) == len(gold) and result["model_failures"][0]["kind"] == "timeout"
    assert result["latency_ms"] is None  # no successful answers to time


def test_unusable_model_text_counts_as_a_failure_not_a_crash(gold, papers):
    result = llm_eval.grade(gold, papers, [raw(g["id"], "I am sorry, I cannot help.") for g in gold])
    assert {f["kind"] for f in result["model_failures"]} == {"bad_response"}


def test_an_answer_missing_from_the_run_is_reported(gold, papers):
    result = llm_eval.grade(gold, papers, [])
    assert len(result["model_failures"]) == len(gold)


def test_a_faithful_model_never_fabricates_and_cannot_score_below_the_rules_in_the_hybrid(gold, papers):
    result = llm_eval.grade(gold, papers, faithful_raws(gold, papers))
    ok = lambda system: sum(c.get("correct", 0) + c.get("correct-null", 0) for f in result["per_system"][system].values() for c in [f])  # noqa: E731

    assert result["verification"]["fields_returned"] == result["verification"]["fields_accepted"] > 0
    assert ok("hybrid") >= ok("rule-based")


def hallucinated_raws(gold, papers):
    """A synthetic model that claims a value for every field the paper does NOT state, using quotes that exist in the paper."""
    answers = []
    for g in gold:
        text = papers[g["id"]].abstract
        sentence = text.replace("\n", " ").split(". ")[0].strip()
        answers.append(raw(g["id"], {
            "study_design": {"value": "cohort study", "quote": sentence},
            "population": {"value": "adults aged 18 to 65 years", "quote": sentence},
            "sample_size": {"participants": 777, "studies": 33, "quote": sentence},
            "intervention": {"value": "cognitive behavioural therapy", "quote": sentence},
            "comparator": {"value": "waiting list control", "quote": sentence},
            "outcomes": {"values": ["quality of life", "mortality"], "quote": sentence},
            "limitations": {"values": ["small sample"], "quote": sentence},
            "findings": [{"quote": "The intervention reduced mortality by 50%.", "kind": "result"}],
        }))
    return answers


def test_a_hallucinating_model_leaks_nothing_and_every_unsupported_claim_is_blocked(gold, papers):
    result = llm_eval.grade(gold, papers, hallucinated_raws(gold, papers))
    verification = result["verification"]

    assert verification["unsupported_claims"] > 0
    assert verification["leaked"] == []  # not one invented value reached the evidence
    assert verification["blocked"] == verification["unsupported_claims"]
    assert verification["fields_accepted"] <= verification["fields_returned"] // 4  # nearly everything was rejected
    assert not [p for p in result["problems"] if p["outcome"] == "fabricated"]
    assert result["per_system"]["hybrid"] == result["per_system"]["rule-based"]  # so the final evidence is unchanged
    assert result["verification"]["rejected_by_reason"]  # and the reasons are recorded


def test_the_report_renders_all_three_systems_and_the_hallucination_section(gold, papers):
    result = llm_eval.grade(gold, papers, hallucinated_raws(gold, papers))
    text = llm_eval.render(result, {"model": "synthetic-model", "response_format": "json_object", "recorded_at": "t"}, wall_seconds=1.23)

    for expected in ("rule-based", "llm-only (verified)", "hybrid", "Hallucination and grounding", "leaked into evidence: 0", "Latency and size", "1.23 s", "synthetic-model"):
        assert expected in text


def test_latency_and_token_summaries(gold, papers):
    raws = [raw(g["id"], {}, latency=100.0 * (i + 1)) for i, g in enumerate(gold)]
    result = llm_eval.grade(gold, papers, raws)

    assert result["latency_ms"]["n"] == len(gold) and result["latency_ms"]["max"] == 100.0 * len(gold)
    assert result["tokens"] == {"prompt": 500 * len(gold), "completion": 80 * len(gold)}


def test_a_saved_run_can_be_regraded_offline_and_contains_no_secrets(gold, papers, tmp_path, monkeypatch, settings):
    from pydantic import SecretStr

    monkeypatch.setattr(llm_eval, "RUNS_DIR", tmp_path)
    cfg = settings.model_copy(update={"llm_base_url": "https://secret-host.example.test/v1", "llm_model": "m/x", "llm_api_key": SecretStr("sk-never-written")})
    raws = faithful_raws(gold, papers)

    path = llm_eval.save_run(raws, cfg, GOLD_FILE, wall_seconds=2.5, concurrency=4)
    content = path.read_text(encoding="utf-8")
    meta, loaded = llm_eval.load_run(path)

    assert "sk-never-written" not in content and "secret-host" not in content  # neither the key nor the endpoint is stored
    assert meta["model"] == "m/x" and meta["wall_seconds"] == 2.5 and meta["gold"] == GOLD_FILE
    assert loaded == raws
    assert llm_eval.grade(gold, papers, loaded) == llm_eval.grade(gold, papers, raws)


def test_the_runner_refuses_to_call_anything_when_no_model_is_configured(monkeypatch, capsys):
    for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NCBI_EMAIL", "a@b.co")
    monkeypatch.setattr(sys, "argv", ["run_llm_evidence_eval.py"])
    monkeypatch.chdir(EVAL_DIR.parent)  # so a stray backend/.env is not picked up by Settings()
    real_settings = llm_eval.Settings
    monkeypatch.setattr(llm_eval, "Settings", lambda: real_settings(_env_file=None))  # ignore any local .env file

    assert llm_eval.main() == 2
    assert "No language model is configured" in capsys.readouterr().err
