"""POST /compare: the side-by-side table, the authors' stated gaps, and the checked analysis. No real model or API is called."""

import pytest
from fastapi.testclient import TestClient

from app.llm.base import LLMError
from app.main import create_app
from app.schemas.comparison import ComparisonRequest
from app.schemas.paper import Paper
from app.services.comparison import ComparisonService, build_table, stated_gaps
from app.services.evidence import RuleBasedEvidenceExtractor
from app.services.synthesis import COMPARE_SYSTEM_PROMPT, UNAVAILABLE_REASONS, EvidenceSynthesizer
from app.services.verification import ClaimVerifier
from tests.test_verification import ScriptedLLM, verdict

TRIAL = ("METHODS: In this randomised controlled trial, 80 adults with chronic low back pain were randomly allocated to yoga or usual care.\n"
         "RESULTS: Pain fell more with yoga (p = 0.01).\n"
         "CONCLUSIONS: Yoga reduced pain more than usual care. A limitation of this study was the short follow-up. "
         "Further research is needed in older adults.")
REVIEW = ("BACKGROUND: Whether yoga helps older people remains unclear.\n"
          "METHODS: We conducted a systematic review of trials in adults with back pain.\n"
          "RESULTS: Twelve trials were included. Yoga improved back pain compared with no exercise.")


def paper(pid, abstract, title):
    source, source_id = pid.split(":", 1)
    return Paper(id=pid, title=title, authors=[], abstract=abstract, source=source, source_id=source_id)


A = paper("pubmed:1", TRIAL, "Yoga for chronic low back pain: a randomized trial")
B = paper("pubmed:2", REVIEW, "Yoga for back pain: a systematic review")
EVIDENCE = {p.id: RuleBasedEvidenceExtractor().extract_sync(p) for p in (A, B)}

DIFFERENCE = {"text": "One paper compared yoga with usual care, the other with no exercise.", "kind": "synthesis",
              "citations": [{"paper": "P1", "quote": "randomly allocated to yoga or usual care"},
                            {"paper": "P2", "quote": "Yoga improved back pain compared with no exercise."}]}
GAP = {"text": "Neither paper reports results specifically for older adults.", "kind": "inference",
       "citations": [{"paper": "P1", "quote": "80 adults with chronic low back pain"},
                     {"paper": "P2", "quote": "trials in adults with back pain"}]}
ONE_PAPER = {"text": "The trial found less pain with yoga.", "kind": "inference", "citations": [{"paper": "P1", "quote": "Pain fell more with yoga"}]}


def service(llm=None, budget=None, verify=True):
    analyst = None
    if llm is not None:
        analyst = EvidenceSynthesizer(llm, top_k=4, verifier=ClaimVerifier(llm) if verify else None, mode="compare")
    return ComparisonService(RuleBasedEvidenceExtractor(), analyst, budget)


# --- the table and the stated gaps (code only) -------------------------------------------------------------------------


def test_the_table_shows_each_papers_rule_based_values_with_quotes():
    rows = {row.dimension: row for row in build_table([A, B], EVIDENCE)}

    assert list(rows) == ["study design", "population", "sample size", "intervention", "comparator", "outcomes", "follow-up",
                          "quantitative results", "qualitative findings", "limitations"]
    assert {r.dimension: r.group for r in rows.values()}["quantitative results"] == "results"
    design = rows["study design"]
    assert design.cells["pubmed:1"].value == "randomized controlled trial" and design.cells["pubmed:2"].value == "systematic review"
    assert design.differs is True
    quote = design.cells["pubmed:1"].quote
    assert TRIAL[quote.start:quote.end] == quote.text  # every value cites the paper's own text


def test_an_unknown_value_is_never_counted_as_a_difference():
    rows = {row.dimension: row for row in build_table([A, B], EVIDENCE)}
    assert rows["limitations"].cells["pubmed:2"].value is None and rows["limitations"].differs is None
    assert all(row.differs is None for row in rows.values() if any(c.value is None for c in row.cells.values()))


def test_stated_gaps_are_the_authors_own_sentences():
    gaps = stated_gaps([A, B], EVIDENCE)
    by_kind = {(g.paper_id, g.kind): g.quote.text for g in gaps}

    assert by_kind[("pubmed:1", "limitation")] == "A limitation of this study was the short follow-up."
    assert by_kind[("pubmed:1", "future research")] == "Further research is needed in older adults."
    assert by_kind[("pubmed:2", "uncertainty")] == "Whether yoga helps older people remains unclear."
    for gap in gaps:
        text = (A if gap.paper_id == "pubmed:1" else B).abstract
        assert text[gap.quote.start:gap.quote.end] == gap.quote.text


@pytest.mark.parametrize("sentence", ["Further details are given in the methods.", "More participants completed the study.",
                                      "The mechanism is clear.", "We collected data on adherence."])
def test_ordinary_sentences_are_not_reported_as_gaps(sentence):
    p = paper("pubmed:9", f"RESULTS: {sentence}", "X")
    assert stated_gaps([p], {p.id: RuleBasedEvidenceExtractor().extract_sync(p)}) == []


# --- the analysis (model, checked) -------------------------------------------------------------------------------------


async def test_without_a_model_the_table_and_gaps_are_returned_and_analysis_is_none():
    result = await service().compare(ComparisonRequest(papers=[A, B]))
    assert result.papers == ["pubmed:1", "pubmed:2"] and result.table and result.stated_gaps
    assert result.analysis is None and result.provider_status == {}


async def test_differences_and_possible_gaps_are_kept_when_checked_and_single_paper_statements_are_dropped():
    llm = ScriptedLLM({"claims": [DIFFERENCE, GAP, ONE_PAPER]}, {"verdicts": [verdict(1), verdict(2)]})
    result = await service(llm).compare(ComparisonRequest(papers=[A, B], question="yoga for back pain"))

    analysis = result.analysis
    assert analysis.status == "answered" and [c.kind for c in analysis.claims] == ["synthesis", "inference"]
    assert all(len(c.paper_ids) == 2 for c in analysis.claims) and analysis.verification == "code+model"
    assert analysis.rejected_claims == 1 and result.provider_status["analysis"].status == "ok"
    assert llm.calls[0]["system"] == COMPARE_SYSTEM_PROMPT and "Research context: yoga for back pain" in llm.calls[0]["user"]
    assert any(r.startswith("Based on 2 of the 2 papers compared") for r in analysis.reasons)


async def test_the_compare_prompt_keeps_gaps_about_these_papers_only():
    for rule in ("POSSIBLE RESEARCH GAP", "about THESE papers only", "never about\n   research in general", "at least two of the papers"):
        assert rule in COMPARE_SYSTEM_PROMPT


@pytest.mark.parametrize("kind", ["rate_limited", "timeout"])
async def test_a_model_failure_explains_itself_and_leaves_the_table_and_gaps(kind):
    llm = ScriptedLLM(LLMError(kind, "x"))
    result = await service(llm).compare(ComparisonRequest(papers=[A, B]))

    assert result.analysis.status == "unavailable" and result.analysis.claims == []
    assert result.analysis.reasons[0] == UNAVAILABLE_REASONS[kind] and result.table and result.stated_gaps
    assert result.provider_status["analysis"].status == "error"


async def test_a_failing_checker_shows_no_unchecked_statement():
    llm = ScriptedLLM({"claims": [DIFFERENCE]}, LLMError("rate_limited", "x"))
    result = await service(llm).compare(ComparisonRequest(papers=[A, B]))
    assert result.analysis.status == "unavailable" and result.analysis.claims == []


async def test_papers_without_abstracts_cannot_be_analysed_and_the_reason_is_given():
    llm = ScriptedLLM({"claims": [DIFFERENCE]})
    no_text = paper("pubmed:3", None, "A paper with no abstract")
    result = await service(llm).compare(ComparisonRequest(papers=[A, no_text]))

    assert llm.calls == [] and result.analysis.status == "insufficient_evidence"
    assert result.analysis.reasons[0].startswith("A comparison needs at least two papers with an abstract to quote; 1 of the 2")


# --- the endpoint ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("papers", [[A], [A, A], [A, B, A, B, A]])
def test_the_request_needs_two_to_four_distinct_papers(settings, papers):
    with TestClient(create_app(settings)) as c:
        response = c.post("/compare", json={"papers": [p.model_dump(mode="json") for p in papers]})
    assert response.status_code == 422


def test_post_compare_returns_the_comparison(settings):
    with TestClient(create_app(settings)) as c:
        response = c.post("/compare", json={"papers": [A.model_dump(mode="json"), B.model_dump(mode="json")]})

    body = response.json()
    assert response.status_code == 200 and body["papers"] == ["pubmed:1", "pubmed:2"]
    assert {row["dimension"] for row in body["table"]} >= {"study design", "population"} and body["stated_gaps"]
    assert body["analysis"] is None  # no model configured in these settings


def test_post_compare_with_a_model_uses_the_checked_analysis(settings):
    app = create_app(settings)
    llm = ScriptedLLM({"claims": [DIFFERENCE, GAP]}, {"verdicts": [verdict(1), verdict(2, "partly")]})
    with TestClient(app) as c:
        app.state.comparison = service(llm)
        body = c.post("/compare", json={"papers": [A.model_dump(mode="json"), B.model_dump(mode="json")]}).json()

    assert [c["kind"] for c in body["analysis"]["claims"]] == ["synthesis"]  # the gap the checker called "partly" is gone
    assert body["analysis"]["rejected_claims"] == 1 and body["provider_status"]["analysis"]["status"] == "ok"


async def test_comparison_quotes_must_be_long_enough_to_show_their_context():
    # The live failure: a false "both papers only studied ..." gap resting on two-word fragments.
    fragments = {"text": "Both papers only examined adults with back pain.", "kind": "inference",
                 "citations": [{"paper": "P1", "quote": "80 adults"}, {"paper": "P2", "quote": "adults with back pain"}]}
    llm = ScriptedLLM({"claims": [fragments, DIFFERENCE]}, {"verdicts": [verdict(1)]})
    result = await service(llm).compare(ComparisonRequest(papers=[A, B]))

    assert [c.kind for c in result.analysis.claims] == ["synthesis"]  # only the well-quoted difference survives
    assert result.analysis.rejected_claims == 1



# --- the richer table: follow-up, quantitative and qualitative results ---------------------------------------------------

FOLLOWED = paper("pubmed:7", "METHODS: Adults did yoga for 12 weeks and were followed up for six months.\n"
                             "RESULTS: Pain fell more with yoga (p = 0.01). Participants valued the group setting.\n"
                             "CONCLUSIONS: Yoga is a feasible option.", "Yoga trial")


def test_follow_up_and_results_rows_quote_the_paper():
    ev = {FOLLOWED.id: RuleBasedEvidenceExtractor().extract_sync(FOLLOWED), B.id: EVIDENCE[B.id]}
    rows = {row.dimension: row for row in build_table([FOLLOWED, B], ev)}

    follow = rows["follow-up"].cells[FOLLOWED.id]
    assert follow.value == "12 weeks; six months" and FOLLOWED.abstract[follow.quote.start:follow.quote.end] == follow.quote.text
    assert rows["quantitative results"].cells[FOLLOWED.id].value == "Pain fell more with yoga (p = 0.01)."
    qualitative = rows["qualitative findings"].cells[FOLLOWED.id]
    assert "Participants valued the group setting." in qualitative.value and "Yoga is a feasible option." in qualitative.value
    assert len(qualitative.quotes) == 2
    assert rows["quantitative results"].differs is None and rows["follow-up"].differs is None  # B has no follow-up: never a difference


def test_durations_in_the_background_or_without_a_study_context_are_ignored():
    background = paper("pubmed:8", "BACKGROUND: Pain lasting 12 weeks is chronic.\nRESULTS: 40 adults improved.", "X")
    assert build_table([background, B], {background.id: RuleBasedEvidenceExtractor().extract_sync(background), B.id: EVIDENCE[B.id]})[6].cells[background.id].value is None


# --- implications -------------------------------------------------------------------------------------------------------------

REAL_WORLD = {"paper": "P1", "scope": "real-world", "text": "Yoga could be offered as an option for adults with chronic low back pain.",
              "quote": "Yoga reduced pain more than usual care."}
ACADEMIC = {"paper": "P2", "scope": "academic", "text": "The review suggests trials in older people may be worth doing.",
            "quote": "Yoga improved back pain compared with no exercise."}


async def test_possible_implications_are_kept_with_their_topic_and_checked():
    llm = ScriptedLLM({"claims": [DIFFERENCE], "implications": [REAL_WORLD, ACADEMIC]}, {"verdicts": [verdict(1), verdict(2), verdict(3)]})
    result = await service(llm).compare(ComparisonRequest(papers=[A, B]))

    topics = [(c.topic, c.paper_ids) for c in result.analysis.claims]
    assert topics == [("difference", ["pubmed:1", "pubmed:2"]), ("real-world implication", ["pubmed:1"]), ("academic implication", ["pubmed:2"])]
    assert "real-world implication" in llm.calls[1]["user"]  # the checker is told what kind of statement it judges


@pytest.mark.parametrize(("implication", "reason"), [
    ({**REAL_WORLD, "text": "Yoga is the best treatment for back pain."}, "an implication must be worded as a possibility"),
    ({**REAL_WORLD, "quote": "Yoga reduced pain"}, "a quote is too short to show its context"),
    ({**REAL_WORLD, "quote": "Yoga cures everything forever and always."}, "a quote does not appear verbatim in the cited paper"),
    ({**REAL_WORLD, "scope": "global"}, "an implication has no usable scope"),
    ({**REAL_WORLD, "paper": "P9"}, "the claim cites a paper that was not provided"),
])
async def test_implications_that_fail_a_check_are_dropped(implication, reason):
    llm = ScriptedLLM({"claims": [DIFFERENCE], "implications": [implication]}, {"verdicts": [verdict(1)]})
    result = await service(llm).compare(ComparisonRequest(papers=[A, B]))
    assert [c.topic for c in result.analysis.claims] == ["difference"] and result.analysis.rejected_claims == 1


async def test_at_most_two_implications_per_paper():
    three = [REAL_WORLD, {**REAL_WORLD, "text": "Yoga might suit primary care."}, {**REAL_WORLD, "text": "Yoga may also help employers."}]
    llm = ScriptedLLM({"claims": [], "implications": three}, {"verdicts": [verdict(1), verdict(2)]})
    result = await service(llm).compare(ComparisonRequest(papers=[A, B]))
    assert len(result.analysis.claims) == 2 and result.analysis.rejected_claims == 1



def test_counts_without_statistics_are_not_reported_as_qualitative_findings():
    counted = paper("pubmed:11", "RESULTS: Following the search, 15 RCTs were retrieved. Women valued supervised sessions.\n"
                                 "CONCLUSIONS: Supervision may help adherence.", "Review")
    ev = {counted.id: RuleBasedEvidenceExtractor().extract_sync(counted), B.id: EVIDENCE[B.id]}
    qualitative = {r.dimension: r for r in build_table([counted, B], ev)}["qualitative findings"].cells[counted.id]
    assert "15 RCTs" not in qualitative.value and "Women valued supervised sessions." in qualitative.value


# --- reliability fixes found from live runs (2026-12-28) ------------------------------------------------------------------------

OBJECTIVE_PAPER = paper("pubmed:21", "OBJECTIVE: To assess yoga in community-dwelling adults aged 65 years or older.\n"
                                     "RESULTS: Falls fell with yoga (OR = 0.96; 95%CI: 0.90-1.02; I2 = 39.5%).", "Yoga in older adults")


async def test_a_comparison_may_quote_a_studys_objective_to_say_what_it_studied():
    describe = {"text": "One trial studied community-dwelling older adults; the other trial studied adults with chronic low back pain.",
                "kind": "synthesis", "citations": [{"paper": "P1", "quote": "To assess yoga in community-dwelling adults aged 65 years or older."},
                                                   {"paper": "P2", "quote": "80 adults with chronic low back pain"}]}
    llm = ScriptedLLM({"claims": [describe]}, {"verdicts": [verdict(1)]})
    result = await service(llm).compare(ComparisonRequest(papers=[OBJECTIVE_PAPER, A]))
    assert [c.topic for c in result.analysis.claims] == ["difference"]


async def test_an_implication_still_cannot_rest_on_an_aim():
    impl = {"paper": "P1", "scope": "real-world", "text": "Yoga could be offered to older adults living at home.",
            "quote": "To assess yoga in community-dwelling adults aged 65 years or older."}
    llm = ScriptedLLM({"claims": [], "implications": [impl]}, {"verdicts": []})
    result = await service(llm).compare(ComparisonRequest(papers=[OBJECTIVE_PAPER, A]))
    assert result.analysis.claims == [] and result.analysis.rejected_claims == 1


async def test_a_quote_cut_short_with_an_added_closing_bracket_is_matched_to_the_papers_text():
    impl = {"paper": "P1", "scope": "academic", "text": "This null result may prompt trials of other fall-prevention approaches.",
            "quote": "Falls fell with yoga (OR = 0.96; 95%CI: 0.90-1.02)"}
    llm = ScriptedLLM({"claims": [], "implications": [impl]}, {"verdicts": [verdict(1)]})
    result = await service(llm).compare(ComparisonRequest(papers=[OBJECTIVE_PAPER, A]))
    quote = result.analysis.claims[0].sources[0].quote
    assert quote.text == "Falls fell with yoga (OR = 0.96; 95%CI: 0.90-1.02" and OBJECTIVE_PAPER.abstract[quote.start:quote.end] == quote.text


async def test_the_compare_prompt_carries_each_papers_rule_based_details():
    llm = ScriptedLLM({"claims": []})
    await service(llm, verify=False).compare(ComparisonRequest(papers=[A, B]))
    assert "Population: adults with chronic low back pain" in llm.calls[0]["user"]
