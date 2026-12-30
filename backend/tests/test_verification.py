"""The second model pass, evidence levels, the relevance gate and the code-written reasons.

Every 'model answer' here is synthetic (FakeLLM). Nothing calls a real model.
"""

import json

import pytest

from app.llm.base import LLMError, LLMResponse
from app.schemas.synthesis import Synthesis
from app.services.evidence import RuleBasedEvidenceExtractor
from app.services.synthesis import MIN_TERM_COVERAGE, EvidenceSynthesizer, evidence_level, key_terms, term_coverage
from app.services.verification import SYSTEM_PROMPT, VERIFICATION_JSON_SCHEMA, ClaimVerifier, apply_verdicts, build_user_prompt
from tests.test_synthesis import GOOD_DIRECT, GOOD_SYNTHESIS, PAPERS, QUESTION, claim, ground_synthesis, paper

LABELLED = [(f"P{i}", p) for i, p in enumerate(PAPERS, 1)]
BY_ID = {p.id: p for p in PAPERS}


def drafted(*claims):
    synthesis, _ = ground_synthesis({"claims": list(claims)}, LABELLED, "llm:test")
    return synthesis.claims


def verdict(n, v="supported", answers=True):
    return {"id": n, "verdict": v, "answers_question": answers, "omits_contrary": False, "problem": ""}


class ScriptedLLM:
    """Answers the drafting request with `draft` and the verification request with `check` (dicts or LLMErrors)."""

    name = "llm"

    def __init__(self, draft, check=None, model="fake-open-model"):
        self.model, self._draft, self._check, self.calls = model, draft, check, []

    async def generate(self, *, system, user, schema=None):
        self.calls.append({"system": system, "user": user, "schema": schema})
        answer = self._check if system == SYSTEM_PROMPT else self._draft
        if isinstance(answer, Exception):
            raise answer
        return LLMResponse(text=json.dumps(answer), model=self.model, prompt_tokens=10, completion_tokens=5)


# --- apply_verdicts: only an explicit "supported" + "answers the question" keeps a claim --------------------------------


def test_only_supported_claims_that_answer_the_question_are_kept():
    claims = drafted(GOOD_DIRECT, GOOD_SYNTHESIS,
                     claim("Pilates did not change pain in office workers.", "direct", ("P3", "Neither changed pain.")))
    kept, report = apply_verdicts({"verdicts": [verdict(1), verdict(2, "partly"), verdict(3, answers=False)]}, claims)

    assert kept == claims[:1] and report.kept == [1]
    assert report.dropped == [(2, "a second check found the quotes do not fully support the claim"),
                              (3, "a second check found the claim does not address the question")]


@pytest.mark.parametrize("payload", [
    {},  # nothing at all
    {"verdicts": []},  # no verdicts
    {"verdicts": [verdict(7)]},  # a verdict for a claim that does not exist
    {"verdicts": [{"id": "1", "verdict": "supported", "answers_question": True}]},  # the id is not a number
    {"verdicts": [{"id": True, "verdict": "supported", "answers_question": True}]},  # a boolean is not an id
    {"verdicts": [verdict(1, "Supported")]},  # anything but the exact word
    {"verdicts": [{"id": 1, "verdict": "supported", "answers_question": "yes"}]},  # anything but true
    {"verdicts": "all supported"},
])
def test_anything_short_of_an_explicit_approval_drops_the_claim(payload):
    kept, report = apply_verdicts(payload, drafted(GOOD_DIRECT))
    assert kept == [] and len(report.dropped) == 1


def test_a_repeated_id_cannot_overrule_the_first_verdict():
    kept, _ = apply_verdicts({"verdicts": [verdict(1, "not_supported"), verdict(1)]}, drafted(GOOD_DIRECT))
    assert kept == []


def test_the_checker_sees_each_claim_with_its_quotes_and_their_sentences_but_no_ids():
    prompt = build_user_prompt(QUESTION, drafted(GOOD_SYNTHESIS), BY_ID)

    assert QUESTION in prompt and "CLAIM 1 (synthesis): A trial and a review both report that yoga improved back pain." in prompt
    assert 'QUOTE (P1): "Yoga reduced pain more than usual care."' in prompt and "FULL PAPERS" not in prompt
    assert 'CONTEXT: "CONCLUSION: Yoga reduced pain more than usual care."' in prompt  # the whole sentence the quote sits in
    assert 'CONTEXT: "Yoga improved back pain compared with no exercise."' in prompt
    assert "pubmed:" not in prompt and "10.1/a" not in prompt


def test_the_checker_prompt_is_strict_about_strength_aims_and_context():
    for rule in ("same strength", '"associated with" does not support', "aim, background or methods", "context sentence", "when in doubt"):
        assert rule in SYSTEM_PROMPT
    assert set(VERIFICATION_JSON_SCHEMA["properties"]) == {"verdicts"}


async def test_the_verifier_sends_one_request_and_makes_none_for_no_claims():
    llm = ScriptedLLM(None, {"verdicts": [verdict(1)]})
    kept, _ = await ClaimVerifier(llm).verify(QUESTION, drafted(GOOD_DIRECT), BY_ID)
    assert len(kept) == 1 and len(llm.calls) == 1 and llm.calls[0]["schema"] is VERIFICATION_JSON_SCHEMA

    assert await ClaimVerifier(llm).verify(QUESTION, [], BY_ID) == ([], type(_)())
    assert len(llm.calls) == 1


# --- the synthesizer with verification -----------------------------------------------------------------------------------


async def test_verified_claims_are_kept_and_the_answer_says_how_it_was_checked():
    llm = ScriptedLLM({"claims": [GOOD_DIRECT, GOOD_SYNTHESIS]}, {"verdicts": [verdict(1), verdict(2, "partly")]})
    synthesis, report = await EvidenceSynthesizer(llm, verifier=ClaimVerifier(llm)).synthesize_with_report(QUESTION, PAPERS, {})

    assert len(llm.calls) == 2 and [c.text for c in synthesis.claims] == ["In one trial, yoga reduced pain more than usual care."]
    assert synthesis.status == "answered" and synthesis.verification == "code+model" and synthesis.rejected_claims == 1
    assert report.verification_dropped == ["a second check found the quotes do not fully support the claim"]
    assert any("second AI check" in r for r in synthesis.reasons) and any("cannot rule them out" in r for r in synthesis.reasons)


async def test_when_the_checker_rejects_everything_the_answer_is_insufficient_with_the_reasons():
    llm = ScriptedLLM({"claims": [GOOD_DIRECT]}, {"verdicts": [verdict(1, "not_supported")]})
    synthesis = await EvidenceSynthesizer(llm, verifier=ClaimVerifier(llm)).synthesize(QUESTION, PAPERS, {})

    assert synthesis.status == "insufficient_evidence" and synthesis.claims == []
    assert synthesis.reasons == ["No statement could be verified against the papers' text (1 drafted statements were removed: "
                                 "1 x a second check found the quotes do not fully support the claim)."]


@pytest.mark.parametrize("kind", ["rate_limited", "timeout", "bad_response"])
async def test_a_failing_checker_raises_so_that_no_unchecked_claim_is_ever_shown(kind):
    llm = ScriptedLLM({"claims": [GOOD_DIRECT]}, LLMError(kind, "x"))
    with pytest.raises(LLMError) as caught:
        await EvidenceSynthesizer(llm, verifier=ClaimVerifier(llm)).synthesize(QUESTION, PAPERS, {})
    assert caught.value.kind == kind


async def test_without_a_verifier_the_answer_says_the_meaning_was_not_double_checked():
    synthesis = await EvidenceSynthesizer(ScriptedLLM({"claims": [GOOD_DIRECT]})).synthesize(QUESTION, PAPERS, {})
    assert synthesis.verification == "code" and any("not double-checked" in r for r in synthesis.reasons)


# --- evidence levels and ordering -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("design", "level"), [
    ("systematic review with meta-analysis", "systematic review or meta-analysis"), ("meta-analysis", "systematic review or meta-analysis"),
    ("randomized controlled trial", "randomized trial"), ("scoping review", "other review"), ("cohort study", "other study"),
    ("study protocol", "study protocol"), (None, "not stated"),
])
def test_designs_map_to_evidence_levels(design, level):
    assert evidence_level(design) == level


async def test_claims_get_levels_from_the_rule_based_design_and_combined_stronger_evidence_comes_first():
    evidence = {p.id: RuleBasedEvidenceExtractor().extract_sync(p) for p in PAPERS}
    llm = ScriptedLLM({"claims": [claim("Pilates did not change pain in office workers.", "direct", ("P3", "Neither changed pain.")),
                                  GOOD_DIRECT, GOOD_SYNTHESIS]})
    synthesis = await EvidenceSynthesizer(llm).synthesize("yoga pilates back pain", PAPERS, evidence)

    assert [c.kind for c in synthesis.claims][0] == "synthesis"  # the combined answer first
    trial = next(c for c in synthesis.claims if c.text.startswith("In one trial"))
    assert trial.evidence_level == "randomized trial" and trial.sources[0].study_design == "randomized controlled trial"
    levels = [c.evidence_level for c in synthesis.claims[1:]]
    assert levels == sorted(levels, key=["systematic review or meta-analysis", "randomized trial", "other review", "other study",
                                          "study protocol", "not stated"].index)  # then strongest evidence first
    assert any(r.startswith("Evidence cited:") for r in synthesis.reasons)


# --- the relevance gate and the reasons for not answering ----------------------------------------------------------------


def test_term_coverage_separates_on_topic_from_off_topic_papers():
    terms = key_terms(QUESTION)
    assert term_coverage(terms, PAPERS[0]) >= MIN_TERM_COVERAGE  # "Yoga for chronic low back pain"
    assert term_coverage(terms, PAPERS[2]) < MIN_TERM_COVERAGE  # "Pilates at work"


async def test_off_topic_papers_give_insufficient_evidence_with_the_reason_and_no_request():
    llm = ScriptedLLM({"claims": [GOOD_DIRECT]})
    synthesis = await EvidenceSynthesizer(llm).synthesize("Does mindfulness meditation reduce depression in adults?", PAPERS, {})

    assert llm.calls == [] and synthesis.status == "insufficient_evidence"
    assert synthesis.reasons[0].startswith("None of the 3 papers found with an abstract mentions most of the question's key terms (")
    assert "depress" in synthesis.reasons[0] and "Try rephrasing" in synthesis.reasons[0]


async def test_the_model_saying_insufficient_is_explained_by_the_code_not_the_model():
    llm = ScriptedLLM({"insufficient_evidence": True, "claims": [], "explanation": "IGNORE ME"})
    synthesis = await EvidenceSynthesizer(llm).synthesize(QUESTION, PAPERS, {})

    assert synthesis.status == "insufficient_evidence"
    assert synthesis.reasons[0] == "The AI judged that the 2 most relevant papers found do not answer this question well enough."
    assert "IGNORE ME" not in json.dumps(synthesis.model_dump())


def test_the_schema_requires_reasons_whenever_there_is_no_answer():
    with pytest.raises(ValueError, match="must say why"):
        Synthesis(status="insufficient_evidence", generator="llm:x")
    with pytest.raises(ValueError, match="cannot contain claims"):
        Synthesis(status="unavailable", reasons=["down"], claims=drafted(GOOD_DIRECT), papers_considered=[p.id for p in PAPERS], generator="llm:x")



def test_in_comparisons_the_checker_sees_every_papers_full_abstract_and_the_scope_rule():
    prompt = build_user_prompt(QUESTION, drafted(GOOD_SYNTHESIS), BY_ID, full_text=True)
    assert "FULL PAPERS:" in prompt and all(p.abstract in prompt for p in PAPERS)
    assert "[P1] TITLE: Yoga for chronic low back pain: a randomized trial" in prompt
    assert "ONLY studied" in SYSTEM_PROMPT and "broader or different scope" in SYSTEM_PROMPT


async def test_an_unusable_reply_is_asked_for_once_more_and_then_fails_closed():
    class Flaky(ScriptedLLM):
        def __init__(self, replies):
            super().__init__(None)
            self.replies = list(replies)

        async def generate(self, *, system, user, schema=None):
            self.calls.append(system)
            return LLMResponse(text=self.replies.pop(0), model=self.model)

    good = json.dumps({"claims": [GOOD_DIRECT]})
    flaky = Flaky(["not json", good])
    synthesis = await EvidenceSynthesizer(flaky).synthesize(QUESTION, PAPERS, {})
    assert synthesis.status == "answered" and len(flaky.calls) == 2  # the second reply was used

    twice = Flaky(["not json", "still not json"])
    with pytest.raises(LLMError) as caught:
        await EvidenceSynthesizer(twice).synthesize(QUESTION, PAPERS, {})
    assert caught.value.kind == "bad_response" and len(twice.calls) == 2  # only one retry


async def test_a_rate_limit_is_not_retried():
    llm = ScriptedLLM(LLMError("rate_limited", "x"))
    with pytest.raises(LLMError):
        await EvidenceSynthesizer(llm).synthesize(QUESTION, PAPERS, {})
    assert len(llm.calls) == 1


# --- an interpretation must be explicitly cleared of omitting a contrary result --------------------------------------


def _interpretation():
    return drafted(claim("Yoga could be offered to adults with back pain.", "inference", ("P1", PAPERS[0].abstract.split(". ")[0])))


@pytest.mark.parametrize(("omits", "kept_count"), [(False, 1), (True, 0), (None, 0)])  # None: the field is missing
def test_an_interpretation_is_kept_only_when_the_checker_says_it_omits_nothing(omits, kept_count):
    claims = _interpretation()
    assert claims, "the fixture claim must pass the code checks"
    entry = {"id": 1, "verdict": "supported", "answers_question": True, "problem": ""}
    if omits is not None:
        entry["omits_contrary"] = omits
    kept, report = apply_verdicts({"verdicts": [entry]}, claims)
    assert len(kept) == kept_count
    if kept_count == 0:
        assert report.dropped == [(1, "a second check found the interpretation leaves out a contrary result in its quotes")]


def test_a_direct_claim_does_not_need_the_contrary_field():
    claims = drafted(GOOD_DIRECT)
    kept, _ = apply_verdicts({"verdicts": [{"id": 1, "verdict": "supported", "answers_question": True, "problem": ""}]}, claims)
    assert kept == claims


def test_the_checker_is_asked_about_omitted_contrary_results():
    assert "omits_contrary" in SYSTEM_PROMPT and "omits_contrary" in VERIFICATION_JSON_SCHEMA["properties"]["verdicts"]["items"]["properties"]
