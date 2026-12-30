"""The Slice 5 evaluation harness. Every 'model answer' here is SYNTHETIC, written to prove the grading logic works.

These tests say nothing about how good any real model is (see evaluation/SYNTHESIS_RESULTS.md for measured results).
"""

import json
import sys

import pytest
from pydantic import SecretStr

from tests.conftest import FIXTURES

EVAL_DIR = FIXTURES.parent.parent / "evaluation"
sys.path.insert(0, str(EVAL_DIR))

import run_synthesis_eval as se  # noqa: E402


@pytest.fixture(scope="module")
def cases():
    return se.build_cases(8)


def faithful(case_id, case):
    """A synthetic model that cites the first two papers it was shown, quoting the last words of each abstract (where the
    conclusion usually is: quoting the opening words would often quote the aim, which the checks rightly reject)."""
    (l1, p1), (l2, p2) = case["labelled"][:2]
    quote = lambda p: " ".join(p.abstract.split()[-6:])  # noqa: E731
    claims = [{"text": "The first paper addresses this.", "kind": "direct", "citations": [{"paper": l1, "quote": quote(p1)}]},
              {"text": "Two papers address this together.", "kind": "synthesis", "citations": [{"paper": l1, "quote": quote(p1)}, {"paper": l2, "quote": quote(p2)}]}]
    return se.RawResult(case_id, json.dumps({"insufficient_evidence": False, "claims": claims}), None, 4000, 600, 900.0)


def test_cases_cover_ten_questions_and_three_controls_with_quotable_papers(cases):
    assert list(cases) == [f"q{n:02d}" for n in range(1, 11)] + ["c01", "c02", "c03"]
    assert [cid for cid, c in cases.items() if c["control"]] == ["c01", "c02", "c03"]
    assert cases["c01"]["question"] == cases["q05"]["question"] and cases["c01"]["papers"] == cases["q02"]["papers"]
    for case in cases.values():
        assert 0 < len(case["labelled"]) <= 8 and all(p.abstract and p.abstract.strip() for _, p in case["labelled"])
        assert [label for label, _ in case["labelled"]] == [f"P{i}" for i in range(1, len(case["labelled"]) + 1)]


def test_faithful_answers_are_kept_and_every_citation_is_a_retrieved_paper(cases):
    result = se.grade(cases, [faithful(cid, c) for cid, c in cases.items()], "synthetic")
    assert all(e["citations_valid"] and e["report"].accepted == 2 and not e["report"].rejected for e in result["cases"].values())


def test_failures_and_unusable_text_are_reported_not_crashing(cases):
    raws = [se.RawResult("q01", None, "rate_limited", latency_ms=50.0), se.RawResult("q02", "sorry, no", None, latency_ms=60.0)]
    result = se.grade(cases, raws, "synthetic")
    assert result["cases"]["q01"]["error"] == "rate_limited" and result["cases"]["q02"]["error"] == "bad_response"
    assert "Requests that failed: 2 of 2" in se.render(result, {"top_k": 8}, None)


def test_invented_citations_are_rejected_and_counted(cases):
    bad = se.RawResult("c02", json.dumps({"claims": [{"text": "Online learning improves grades.", "kind": "direct",
                                                       "citations": [{"paper": "P42", "quote": "online learning"}]}]}), None, 1, 1, 1.0)
    result = se.grade(cases, [bad], "synthetic")
    entry = result["cases"]["c02"]
    assert entry["synthesis"].status == "insufficient_evidence" and entry["synthesis"].claims == []
    assert result["reasons"] == {"the claim cites a paper that was not provided": 1}


def test_a_saved_run_contains_no_secret_and_replays_identically(cases, tmp_path, monkeypatch, settings):
    monkeypatch.setattr(se, "RUNS_DIR", tmp_path)
    cfg = settings.model_copy(update={"llm_base_url": "https://secret-host.example.test/v1", "llm_model": "m/x", "llm_api_key": SecretStr("sk-never-written")})
    raws = [faithful(cid, c) for cid, c in cases.items()]

    path = se.save_run(raws, cfg, 8, 65.0)
    content = path.read_text(encoding="utf-8")
    meta, loaded = se.load_run(path)

    assert "sk-never-written" not in content and "secret-host" not in content
    assert meta["kind"] == "synthesis" and meta["top_k"] == 8 and loaded == raws
    assert se.render(se.grade(cases, loaded, "m/x"), meta, None) == se.render(se.grade(cases, raws, "m/x"), meta, None)


def test_the_judgment_sheet_keeps_existing_judgments_and_the_report_counts_them(cases):
    result = se.grade(cases, [faithful("q01", cases["q01"])], "synthetic")
    first = se.judgment_sheet(result, cases, {})
    assert [row["judgment"] for row in first["q01"]["claims"]] == [None, None]

    first["q01"]["claims"][0].update(judgment="supported")
    first["q01"]["claims"][1].update(judgment="partly", note="overstates")
    again = se.judgment_sheet(result, cases, first)
    assert [row["judgment"] for row in again["q01"]["claims"]] == ["supported", "partly"]

    text = se.render(result, {"top_k": 8}, again)
    assert "supported 1, partly 1, unsupported 0 (n=2)" in text and "overstates" in text


def test_an_incomplete_sheet_is_flagged(cases):
    result = se.grade(cases, [faithful("q01", cases["q01"])], "synthetic")
    assert "Incomplete:** 0 of 2" in se.render(result, {"top_k": 8}, se.judgment_sheet(result, cases, {}))


def test_the_runner_refuses_to_call_anything_when_no_model_is_configured(monkeypatch, capsys):
    for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NCBI_EMAIL", "a@b.co")
    monkeypatch.setattr(sys, "argv", ["run_synthesis_eval.py"])
    real_settings = se.Settings
    monkeypatch.setattr(se, "Settings", lambda: real_settings(_env_file=None))  # ignore any local .env file

    assert se.main() == 2
    assert "No language model is configured" in capsys.readouterr().err


# --- full-pipeline runs: every model call recorded, replayed offline through the app's own code --------------------------


def full_raw(case_id, case, verdicts):
    (l1, p1), (l2, p2) = case["labelled"][:2]
    quote = lambda p: " ".join(p.abstract.split()[-6:])  # noqa: E731
    draft = {"claims": [{"text": "The first paper addresses this.", "kind": "direct", "citations": [{"paper": l1, "quote": quote(p1)}]},
                        {"text": "Two papers address this together.", "kind": "synthesis",
                         "citations": [{"paper": l1, "quote": quote(p1)}, {"paper": l2, "quote": quote(p2)}]}]}
    calls = [{"role": "draft", "text": json.dumps(draft), "error": None, "latency_ms": 900.0},
             {"role": "check", "text": json.dumps({"verdicts": verdicts}), "error": None, "latency_ms": 400.0}]
    return se.RawResult(case_id, None, None, 10, 5, 1300.0, calls=calls)


def test_a_full_pipeline_run_replays_through_the_verifier(cases):
    case = cases["q01"]
    verdicts = [{"id": 1, "verdict": "supported", "answers_question": True, "omits_contrary": False, "problem": ""},
                {"id": 2, "verdict": "partly", "answers_question": True, "omits_contrary": False, "problem": "x"}]
    result = se.grade(cases, [full_raw("q01", case, verdicts)], "m")
    entry = result["cases"]["q01"]

    assert entry["kept"] == 1 and entry["synthesis"].verification == "code+model"
    assert result["reasons"] == {"a second check found the quotes do not fully support the claim": 1}


def test_a_recorded_checker_failure_replays_as_a_failure(cases):
    raw = full_raw("q01", cases["q01"], [])
    raw.calls[1] = {"role": "check", "text": None, "error": "rate_limited", "latency_ms": 10.0}
    assert se.grade(cases, [raw], "m")["cases"]["q01"]["error"] == "rate_limited"


def test_the_compare_set_pairs_the_top_two_papers_of_six_test_questions():
    cmp = se.build_cases(8, "compare")
    assert list(cmp) == [f"cmp-t0{n}" for n in range(1, 7)]
    assert all(c["mode"] == "compare" and len(c["labelled"]) == 2 and c["question"].startswith("Compare these papers") for c in cmp.values())
