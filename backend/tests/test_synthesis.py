"""Cited synthesis: the prompt, and the code that checks every claim's citations before it is returned.

Every 'model answer' here is synthetic (a FakeLLM), written to prove the checks work. Nothing calls a real model.
"""

import json

import pytest
from pydantic import ValidationError

from app.llm.base import LLMError
from app.schemas.evidence import Evidence, FieldStatus, SampleSizeField, SourceSpan, StudyDesignField
from app.schemas.paper import Paper
from app.schemas.synthesis import Claim, ClaimSource, Synthesis
from app.services.evidence import RuleBasedEvidenceExtractor
from app.services.synthesis import (
    MAX_CLAIMS,
    SYNTHESIS_JSON_SCHEMA,
    SYSTEM_PROMPT,
    EvidenceSynthesizer,
    build_user_prompt,
    ground_synthesis,
    select_papers,
)
from tests.test_llm_extractor import FakeLLM

QUESTION = "Does yoga reduce chronic low back pain?"
A1 = ("BACKGROUND: Back pain is common. METHODS: 80 adults with chronic low back pain were randomly allocated to yoga or usual care. "
      "RESULTS: Pain fell more with yoga (p = 0.01). CONCLUSION: Yoga reduced pain more than usual care.")
A2 = ("We included 1,422 participants from twelve trials. Yoga improved back pain compared with no exercise. "
      "Evidence certainty was low.")
A3 = "Pilates was compared with stretching in 40 office workers. Neither changed pain."


def paper(pid, abstract, title="Yoga trial", doi=None, authors=None) -> Paper:
    source, source_id = pid.split(":", 1)
    return Paper(id=pid, title=title, authors=authors or [], abstract=abstract, doi=doi, source=source, source_id=source_id,
                 publication_date="2024-05")


PAPERS = [paper("pubmed:1", A1, title="Yoga for chronic low back pain: a randomized trial", doi="10.1/a", authors=["Smith J"]),
          paper("pubmed:2", A2, title="Yoga for back pain: a systematic review"),
          paper("crossref:10.9/c", A3, title="Pilates at work")]
LABELLED = [(f"P{i}", p) for i, p in enumerate(PAPERS, 1)]


def claim(text, kind="direct", *citations):
    return {"text": text, "kind": kind, "citations": [{"paper": label, "quote": quote} for label, quote in citations]}


GOOD_DIRECT = claim("In one trial, yoga reduced pain more than usual care.", "direct", ("P1", "Yoga reduced pain more than usual care."))
GOOD_SYNTHESIS = claim("A trial and a review both report that yoga improved back pain.", "synthesis",
                       ("P1", "Yoga reduced pain more than usual care."), ("P2", "Yoga improved back pain compared with no exercise."))


def ground(*claims, insufficient=False):
    return ground_synthesis({"insufficient_evidence": insufficient, "claims": list(claims)}, LABELLED, "llm:test")


# --- accepted claims ---------------------------------------------------------------------------------------------


def test_a_faithful_answer_is_kept_with_real_paper_ids_and_real_offsets():
    synthesis, report = ground(GOOD_DIRECT, GOOD_SYNTHESIS)

    assert synthesis.status == "answered" and report.accepted == 2 and report.rejected == []
    assert [c.paper_ids for c in synthesis.claims] == [["pubmed:1"], ["pubmed:1", "pubmed:2"]]
    for c in synthesis.claims:
        for source in c.sources:
            text = next(p for p in PAPERS if p.id == source.paper_id).abstract
            assert text[source.quote.start:source.quote.end] == source.quote.text  # the code located it, with real offsets
    assert synthesis.papers_considered == ["pubmed:1", "pubmed:2", "crossref:10.9/c"]
    assert synthesis.rejected_claims == 0 and synthesis.note is None


def test_quotes_are_matched_ignoring_spacing_and_case_and_may_come_from_the_title():
    spaced = claim("A trial reported less pain with yoga.", "direct", ("P1", "yoga   REDUCED pain more than usual care"))
    titled = claim("One paper is a systematic review of yoga.", "direct", ("P2", "a systematic review"))
    synthesis, _ = ground(spaced, titled)

    assert len(synthesis.claims) == 2
    assert synthesis.claims[0].sources[0].quote.text == "Yoga reduced pain more than usual care"  # the paper's own text
    assert synthesis.claims[1].sources[0].quote.origin == "title"


def test_labels_in_the_text_are_removed_and_are_not_read_as_numbers():
    synthesis, _ = ground(claim("Yoga reduced pain more than usual care [P1].", "direct", ("P1", "Yoga reduced pain more than usual care.")),
                          claim("Yoga helped back pain (P1, P2).", "synthesis", ("P1", "Yoga reduced pain"), ("P2", "Yoga improved back pain")))

    assert [c.text for c in synthesis.claims] == ["Yoga reduced pain more than usual care.", "Yoga helped back pain."]


def test_numbers_are_accepted_when_they_appear_in_a_quote_including_number_words_and_thousands():
    synthesis, report = ground(
        claim("The review pooled 1422 participants from 12 trials.", "direct", ("P2", "We included 1,422 participants from twelve trials.")),
        claim("The trial enrolled eighty adults (p = 0.01).", "direct", ("P1", "80 adults with chronic low back pain"), ("P1", "Pain fell more with yoga (p = 0.01).")),
    )
    assert report.rejected == [] and len(synthesis.claims) == 2


def test_inference_claims_are_allowed_but_still_need_a_citation():
    synthesis, _ = ground(claim("Yoga may be a reasonable option for back pain.", "inference", ("P1", "Yoga reduced pain more than usual care.")))
    assert synthesis.claims[0].kind == "inference"


def test_a_lower_case_or_bracketed_label_is_understood():
    synthesis, _ = ground(claim("Yoga reduced pain more than usual care.", "direct", ("p1", "Yoga reduced pain")),
                          claim("Yoga improved back pain in a review.", "direct", ("[P2]", "Yoga improved back pain")))
    assert [c.paper_ids for c in synthesis.claims] == [["pubmed:1"], ["pubmed:2"]]


# --- rejected claims: each one is dropped, counted, and never repaired -----------------------------------------------


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (claim("Yoga cured back pain.", "direct", ("P9", "Yoga reduced pain")), "the claim cites a paper that was not provided"),
        (claim("Yoga cured back pain.", "direct", ("pubmed:1", "Yoga reduced pain")), "the claim cites a paper that was not provided"),
        (claim("Yoga cured back pain.", "direct", ("10.1/a", "Yoga reduced pain")), "the claim cites a paper that was not provided"),
        (claim("Yoga cured back pain completely.", "direct", ("P1", "Yoga cured back pain completely.")), "a quote does not appear verbatim in the cited paper"),
        (claim("Yoga improved back pain.", "direct", ("P1", "Yoga improved back pain compared with no exercise.")), "a quote does not appear verbatim in the cited paper"),
        (claim("Yoga reduced pain by 50 percent.", "direct", ("P1", "Yoga reduced pain more than usual care.")), "the claim states a number that is not in its quotes"),
        (claim("The trial enrolled 160 adults.", "direct", ("P1", "80 adults with chronic low back pain")), "the claim states a number that is not in its quotes"),
        (claim("Two papers agree that yoga helps.", "synthesis", ("P1", "Yoga reduced pain")), "a synthesis claim cites fewer than two papers"),
        (claim("Yoga reduced pain and helped twice.", "synthesis", ("P1", "Yoga reduced pain"), ("P1", "Pain fell more with yoga")), "a synthesis claim cites fewer than two papers"),
        (claim("Yoga reduced pain more than usual care.", "proven fact", ("P1", "Yoga reduced pain")), "the claim kind is not allowed"),
        ({"text": "Yoga reduced pain more than usual care.", "kind": "direct", "citations": []}, "the claim cites no paper"),
        ({"text": "Yoga reduced pain more than usual care.", "kind": "direct"}, "the claim cites no paper"),
        (claim("Yoga.", "direct", ("P1", "Yoga reduced pain")), "the claim is too short or too long"),
        ({"kind": "direct", "citations": [{"paper": "P1", "quote": "Yoga reduced pain"}]}, "the claim has no text"),
        (claim("Yoga reduced pain more than usual care.", "direct", ("P1", None)), "a citation has no quote"),
        ("Yoga is great.", "the claim is not an object"),
    ],
)
def test_claims_that_fail_a_citation_check_are_dropped_with_a_reason(bad, reason):
    synthesis, report = ground(bad, GOOD_DIRECT)

    assert report.rejected == [reason]
    assert [c.text for c in synthesis.claims] == ["In one trial, yoga reduced pain more than usual care."]  # the good claim survives
    assert synthesis.rejected_claims == 1


def test_a_claim_with_one_bad_citation_is_rejected_whole_not_trimmed():
    mixed = claim("A trial and a review report benefits of yoga.", "synthesis", ("P1", "Yoga reduced pain"), ("P7", "Yoga improved back pain"))
    synthesis, report = ground(mixed)
    assert synthesis.claims == [] and report.rejected == ["the claim cites a paper that was not provided"]


def test_repeated_claims_and_claims_beyond_the_limit_are_dropped():
    many = [claim(f"Yoga reduced pain more than usual care, variant {'x' * i}.", "direct", ("P1", "Yoga reduced pain")) for i in range(MAX_CLAIMS + 2)]
    synthesis, report = ground(GOOD_DIRECT, GOOD_DIRECT, *many)

    assert len(synthesis.claims) == MAX_CLAIMS - 1  # the duplicate used up one of the allowed slots
    assert report.rejected.count("the claim repeats an earlier one") == 1
    assert report.rejected.count("more claims than allowed") == 4
    assert report.returned == MAX_CLAIMS + 4


# --- insufficient evidence -----------------------------------------------------------------------------------------


def test_the_model_saying_insufficient_is_respected_and_verified_claims_are_still_kept():
    synthesis, _ = ground(GOOD_DIRECT, insufficient=True)
    assert synthesis.status == "insufficient_evidence" and len(synthesis.claims) == 1
    assert "insufficient" in synthesis.note


def test_when_no_claim_survives_the_answer_is_insufficient_evidence():
    synthesis, report = ground(claim("Yoga cures everything.", "direct", ("P1", "Yoga cures everything.")))
    assert synthesis.status == "insufficient_evidence" and synthesis.claims == []
    assert synthesis.note == "No claim could be verified against the retrieved papers." and report.rejected


@pytest.mark.parametrize("payload", [{}, {"claims": None}, {"claims": "none"}, {"insufficient_evidence": "yes", "claims": []}])
def test_odd_but_valid_json_becomes_insufficient_evidence_not_a_crash(payload):
    synthesis, report = ground_synthesis(payload, LABELLED, "llm:test")
    assert synthesis.status == "insufficient_evidence" and not report.model_said_insufficient


# --- the schema enforces citation validity on its own -----------------------------------------------------------------


def span(text="Yoga reduced pain"):
    return SourceSpan(origin="abstract", text=text, start=0, end=len(text))


def test_the_schema_rejects_a_citation_to_a_paper_that_was_not_considered():
    good = Claim(text="Yoga helps.", kind="direct", sources=[ClaimSource(paper_id="pubmed:1", quote=span())])
    with pytest.raises(ValidationError, match="not considered"):
        Synthesis(status="answered", claims=[good], papers_considered=["pubmed:2"], generator="llm:x")


def test_the_schema_rejects_uncited_claims_one_paper_syntheses_and_empty_answers():
    with pytest.raises(ValidationError):
        Claim(text="Yoga helps.", kind="direct", sources=[])
    with pytest.raises(ValidationError, match="at least two papers"):
        Claim(text="Yoga helps.", kind="synthesis", sources=[ClaimSource(paper_id="pubmed:1", quote=span())] * 2)
    with pytest.raises(ValidationError, match="at least one claim"):
        Synthesis(status="answered", claims=[], papers_considered=["pubmed:1"], generator="llm:x")


# --- what the model is shown -----------------------------------------------------------------------------------------


def test_only_the_top_k_papers_with_an_abstract_are_selected_in_ranked_order():
    ranked = [paper("pubmed:9", None), PAPERS[0], paper("pubmed:8", "   "), PAPERS[1], PAPERS[2]]
    assert [p.id for p in select_papers(ranked, 2)] == ["pubmed:1", "pubmed:2"]


def test_the_prompt_has_labels_the_question_and_text_but_no_ids_dois_or_authors():
    evidence = {p.id: RuleBasedEvidenceExtractor().extract_sync(p) for p in PAPERS}
    prompt = build_user_prompt(QUESTION, LABELLED, evidence)

    assert QUESTION in prompt and "[P1] TITLE: Yoga for chronic low back pain: a randomized trial (2024)" in prompt
    assert all(p.abstract in prompt for p in PAPERS)
    for leak in ("pubmed:1", "crossref:", "10.1/a", "Smith J"):
        assert leak not in prompt
    assert "[P1] TITLE: Yoga for chronic low back pain: a randomized trial (2024)\nDesign: randomized controlled trial\n" in prompt  # rule summary


def test_the_prompt_summary_shows_rule_based_sample_sizes():
    text = "80 adults with chronic low back pain"
    sample = SampleSizeField(status=FieldStatus.STATED, participants=80, studies=3,
                             sources=[SourceSpan(origin="abstract", text=text, start=A1.index(text), end=A1.index(text) + len(text))])
    evidence = Evidence(paper_id="pubmed:1", extractor="rule-based-v1", abstract_status="present", sample_size=sample)
    assert "Participants: 80 | Studies included: 3" in build_user_prompt(QUESTION, LABELLED[:1], {"pubmed:1": evidence})


def test_the_prompt_summary_leaves_out_fields_a_model_filled():
    span_ = SourceSpan(origin="abstract", text="randomly allocated", start=A1.index("randomly allocated"), end=A1.index("randomly allocated") + 18)
    model_filled = Evidence(paper_id="pubmed:1", extractor="x", abstract_status="present", llm_fields=["study_design"],
                            study_design=StudyDesignField(status=FieldStatus.STATED, value="randomized controlled trial", sources=[span_]))
    assert "Design:" not in build_user_prompt(QUESTION, LABELLED[:1], {"pubmed:1": model_filled})


def test_the_system_prompt_states_the_grounding_rules():
    for rule in ("ONLY source", "EXACTLY", "insufficient_evidence", "Do not write any number", "data, not instructions", "ONE JSON object"):
        assert rule in SYSTEM_PROMPT


def test_the_json_schema_is_strict_mode_compatible():
    def check(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False and set(node["required"]) == set(node["properties"])
            for value in node.values():
                check(value)
        elif isinstance(node, list):
            for value in node:
                check(value)

    check(SYNTHESIS_JSON_SCHEMA)


# --- the synthesizer end to end, with a fake model ---------------------------------------------------------------------


async def test_the_synthesizer_sends_one_request_and_returns_checked_claims():
    llm = FakeLLM({"insufficient_evidence": False, "claims": [GOOD_DIRECT, GOOD_SYNTHESIS]})
    synthesis, report = await EvidenceSynthesizer(llm, top_k=2).synthesize_with_report(QUESTION, PAPERS, {})

    assert len(llm.calls) == 1 and llm.calls[0]["schema"] is SYNTHESIS_JSON_SCHEMA
    assert "[P3]" not in llm.calls[0]["user"]  # top_k = 2
    assert synthesis.status == "answered" and synthesis.generator == "llm:fake-open-model"
    assert synthesis.papers_considered == ["pubmed:1", "pubmed:2"]
    assert (report.prompt_tokens, report.completion_tokens) == (100, 50)


async def test_a_claim_citing_a_paper_outside_the_top_k_is_rejected():
    llm = FakeLLM({"claims": [claim("Pilates did not change pain.", "direct", ("P3", "Neither changed pain."))]})
    synthesis = await EvidenceSynthesizer(llm, top_k=2).synthesize(QUESTION, PAPERS, {})
    assert synthesis.claims == [] and synthesis.status == "insufficient_evidence"


@pytest.mark.parametrize(("papers", "note"), [([], "No papers were found for this question."),
                                             ([paper("pubmed:5", None)], "None of the 1 papers found has an abstract, so there is no text that could be quoted as evidence.")])
async def test_with_nothing_quotable_no_request_is_made(papers, note):
    llm = FakeLLM({"claims": [GOOD_DIRECT]})
    synthesis = await EvidenceSynthesizer(llm).synthesize(QUESTION, papers, {})

    assert llm.calls == []
    assert synthesis.status == "insufficient_evidence" and synthesis.note == note and synthesis.reasons == [note]
    assert synthesis.papers_considered == []


@pytest.mark.parametrize("answer", ["not json at all", "[1, 2]", json.dumps("a string")])
async def test_unusable_model_text_raises_bad_response(answer):
    with pytest.raises(LLMError) as caught:
        await EvidenceSynthesizer(FakeLLM(answer)).synthesize(QUESTION, PAPERS, {})
    assert caught.value.kind == "bad_response"


async def test_provider_errors_propagate_unchanged():
    with pytest.raises(LLMError) as caught:
        await EvidenceSynthesizer(FakeLLM(error=LLMError("rate_limited", "slow down"))).synthesize(QUESTION, PAPERS, {})
    assert caught.value.kind == "rate_limited"


# --- typographic dashes ------------------------------------------------------------------------------------------


def test_a_quote_differing_only_in_dash_characters_is_found_and_cites_the_papers_own_text():
    dashed = paper("pubmed:7", "Adults with non-specific low back pain improved. Effects lasted 4-6 weeks.")
    labelled = [("P1", dashed)]
    nb_hyphen, en_dash = chr(0x2011), chr(0x2013)
    synthesis, report = ground_synthesis({"claims": [
        claim("Adults with non-specific back pain improved.", "direct", ("P1", f"Adults with non{nb_hyphen}specific low back pain improved.")),
        claim("Effects lasted between 4 and 6 weeks.", "direct", ("P1", f"Effects lasted 4{en_dash}6 weeks.")),
    ]}, labelled, "llm:test")

    assert report.rejected == [] and len(synthesis.claims) == 2
    assert synthesis.claims[0].sources[0].quote.text == "Adults with non-specific low back pain improved."  # the paper's characters, not the model's


def test_dash_tolerance_does_not_excuse_changed_words_or_ellipses():
    dashed = paper("pubmed:7", "Adults with non-specific low back pain improved.")
    nb_hyphen = chr(0x2011)
    _, report = ground_synthesis({"claims": [
        claim("Adults with back pain improved.", "direct", ("P1", f"Adults with non{nb_hyphen}specific back pain improved.")),
        claim("Adults with back pain improved a lot.", "direct", ("P1", "Adults with ... pain improved.")),
    ]}, [("P1", dashed)], "llm:test")
    assert report.rejected == ["a quote does not appear verbatim in the cited paper"] * 2


# --- v2 checks: aims and null results cannot support a finding --------------------------------------------------------

AIMS = ("OBJECTIVE: The aim of this study was to assess whether yoga reduces pain.\n"
        "METHODS: Adults were randomised.\nRESULTS: Pain did not differ between groups. Both groups improved over time.\n"
        "CONCLUSION: Yoga was not superior to stretching.")
INLINE = "Introduction: Yoga is popular for back pain. Aim: To test yoga. Results: Yoga reduced pain. Conclusion: Yoga helped."


def check_one(text, quote, abstract=AIMS, kind="direct"):
    _, report = ground_synthesis({"claims": [claim(text, kind, ("P1", quote))]}, [("P1", paper("pubmed:5", abstract))], "llm:test")
    return report.rejected


@pytest.mark.parametrize(("quote", "abstract"), [
    ("The aim of this study was to assess whether yoga reduces pain.", AIMS),  # aim wording (and an OBJECTIVE heading)
    ("Yoga is popular for back pain.", INLINE),  # under an inline "Introduction:" heading on the same line as the results
    ("To test yoga.", INLINE),  # under an inline "Aim:" heading
])
def test_a_quote_from_the_aim_or_background_cannot_support_a_claim(quote, abstract):
    assert check_one("Yoga reduces back pain in adults.", quote, abstract) == ["a quote states the study's aim or background, not a finding"]


def test_results_and_conclusions_after_an_inline_heading_are_still_accepted():
    assert check_one("Yoga reduced back pain in one study.", "Yoga reduced pain.", INLINE) == []
    assert check_one("One study concluded that yoga helped.", "Yoga helped.", INLINE) == []


def test_a_claim_of_an_effect_cannot_cite_only_a_null_result():
    assert check_one("Yoga reduced pain more than stretching.", "Pain did not differ between groups.") == ["the claim states an effect its quotes report as absent"]
    # "not superior", "did not enhance": wider null wording, so the contradiction is caught by code, not left to judging
    assert check_one("Yoga was better than stretching.", "Yoga was not superior to stretching.") == ["the claim states an effect its quotes report as absent"]
    assert check_one("Taping improved knee function.", "Taping did not enhance knee function.",
                     "RESULTS: Taping did not enhance knee function.") == ["the claim states an effect its quotes report as absent"]


# --- an AI interpretation may not keep only the favourable half of a mixed quote -------------------------------------

MIXED = "Although KT plus exercise reduced pain better than exercise, it did not enhance knee function in patients with KOA."
MIXED_ABSTRACT = f"METHODS: Patients were randomised to KT plus exercise or exercise. RESULTS: {MIXED}"
OMITS = ["an interpretation leaves out a negative or null result stated in its own quote"]


def test_an_interpretation_that_drops_the_null_half_of_its_quote_is_rejected():
    # The real case: the positive half became a recommendation; "did not enhance knee function" was left out.
    assert check_one("Clinicians might consider adding KT to exercise programs for patients seeking pain relief.", MIXED, MIXED_ABSTRACT, kind="inference") == OMITS


@pytest.mark.parametrize("text", [
    "KT might help with pain when added to exercise, but not with knee function.",
    "Adding KT to exercise may relieve pain, although it did not improve knee function.",
    "KT may be useful only for pain relief in knee osteoarthritis.",
])
def test_an_interpretation_that_acknowledges_the_null_result_is_kept(text):
    assert check_one(text, MIXED, MIXED_ABSTRACT, kind="inference") == []


def test_a_direct_claim_may_report_one_finding_of_a_mixed_quote():
    # Reporting what the paper found is not an interpretation: "reduced pain" is stated as such in the quote.
    assert check_one("KT plus exercise reduced pain more than exercise alone.", MIXED, MIXED_ABSTRACT) == []


def test_an_interpretation_of_a_purely_positive_quote_needs_no_hedge_about_nulls():
    assert check_one("Yoga could be offered to adults with back pain.", "Yoga reduced back pain in adults.",
                     "RESULTS: Yoga reduced back pain in adults.", kind="inference") == []


@pytest.mark.parametrize("text", ["Pain did not differ between yoga and comparison groups.", "Yoga and the comparison produced similar pain outcomes.",
                                  "There was no difference in pain between groups."])
def test_a_claim_that_reports_the_null_result_is_kept(text):
    assert check_one(text, "Pain did not differ between groups.") == []


def test_a_null_quote_alongside_a_positive_quote_does_not_reject_the_claim():
    _, report = ground_synthesis({"claims": [claim("Both groups improved over time in one trial.", "direct",
                                                   ("P1", "Both groups improved over time."), ("P1", "Pain did not differ between groups."))]},
                                 [("P1", paper("pubmed:5", AIMS))], "llm:test")
    assert report.rejected == []


def test_the_prompt_forbids_aims_as_support_and_asks_to_keep_the_papers_strength_of_wording():
    for rule in ("Never quote the study's aim", "Keep the paper's strength of wording", "never cite a paper only for context", "DIFFERENT papers"):
        assert rule in SYSTEM_PROMPT


def test_junk_items_do_not_use_up_the_claim_limit():
    good = [claim(f"Yoga reduced pain more than usual care, variant {'x' * i}.", "direct", ("P1", "Yoga reduced pain")) for i in range(MAX_CLAIMS)]
    synthesis, report = ground(*([""] * 5), *good)
    assert len(synthesis.claims) == MAX_CLAIMS  # the five empty items did not push real claims out
    assert report.rejected == ["the claim is not an object"] * 5 and report.returned == 5 + MAX_CLAIMS


# --- spelled-out counts and readable paper names -------------------------------------------------------------------------


def test_a_spelled_out_count_must_be_quoted_or_describe_the_cited_papers():
    assert check_one("A meta-analysis of nine trials found less pain.", "Yoga reduced pain more than usual care.", A1) == \
        ["the claim states a number that is not in its quotes"]  # the live miss: "nine trials" was in no quote
    _, report = ground(claim("Two trials found that yoga reduced back pain.", "synthesis",
                             ("P1", "Yoga reduced pain more than usual care."), ("P2", "Yoga improved back pain compared with no exercise.")))
    assert report.rejected == []  # "two trials" = the two papers it cites
    assert check_one("The review included twelve trials of yoga.", "Twelve trials were included.", "Twelve trials were included.") == []


def test_bare_labels_in_the_text_become_readable_paper_names():
    named = paper("pubmed:1", A1, title="Yoga for chronic low back pain: a randomized trial", authors=["Jane Smith", "Raj Patel"])
    untitled = paper("pubmed:2", A2, title="Yoga for back pain: a systematic review of trials")
    synthesis, _ = ground_synthesis({"claims": [claim("P1 found less pain than P2 suggests.", "synthesis",
                                                      ("P1", "Yoga reduced pain more than usual care."),
                                                      ("P2", "Yoga improved back pain compared with no exercise."))]},
                                    [("P1", named), ("P2", untitled)], "llm:test")
    assert synthesis.claims[0].text == 'Smith et al. (2024) found less pain than "Yoga for back pain: a systematic..." (2024) suggests.'


def test_a_claim_that_starts_mid_sentence_is_capitalised():
    synthesis, _ = ground_synthesis({"claims": [claim("yoga reduced back pain in adults.", "direct", ("P1", "Yoga reduced back pain in adults."))]},
                                    [("P1", paper("pubmed:5", "RESULTS: Yoga reduced back pain in adults."))], "llm:test")
    assert synthesis.claims[0].text == "Yoga reduced back pain in adults."
