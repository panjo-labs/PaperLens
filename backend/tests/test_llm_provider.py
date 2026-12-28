"""The language-model provider layer. All HTTP is mocked: no test here (or anywhere in the normal suite) calls a real model."""

import json

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.config import Settings
from app.llm.base import LLMError, parse_json_object
from app.llm.open_weight import OpenWeightLLMProvider
from app.providers.rate_limit import RateLimiter

BASE = "https://llm.example.test/v1"
URL = f"{BASE}/chat/completions"
SECRET = "sk-test-secret-123"


def completion(content='{"ok": true}', *, finish="stop", model="served-model", usage=True) -> dict:
    body = {"model": model, "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": finish}]}
    if usage:
        body["usage"] = {"prompt_tokens": 120, "completion_tokens": 45}
    return body


@pytest.fixture
def llm_settings(settings) -> Settings:
    return settings.model_copy(update={"llm_base_url": BASE, "llm_model": "test-model", "llm_api_key": SecretStr(SECRET)})


@pytest.fixture
async def http():
    async with httpx.AsyncClient() as client:
        yield client


def make(http, settings, **overrides) -> OpenWeightLLMProvider:
    return OpenWeightLLMProvider(http, settings.model_copy(update=overrides) if overrides else settings, rate_limiter=RateLimiter(1000))


async def ask(provider, **kwargs):
    return await provider.generate(system="SYSTEM", user="USER", **kwargs)


# --- request shape ------------------------------------------------------------------------------


@respx.mock
async def test_a_valid_answer_is_returned_with_model_and_token_usage(http, llm_settings):
    respx.post(URL).respond(json=completion('{"a": 1}'))

    answer = await ask(make(http, llm_settings))

    assert (answer.text, answer.model, answer.prompt_tokens, answer.completion_tokens) == ('{"a": 1}', "served-model", 120, 45)


@respx.mock
async def test_request_is_a_deterministic_chat_completion_with_json_mode(http, llm_settings):
    route = respx.post(URL).respond(json=completion())

    await ask(make(http, llm_settings, llm_max_output_tokens=777))

    request = route.calls.last.request
    body = json.loads(request.content)
    assert body["model"] == "test-model"
    assert body["messages"] == [{"role": "system", "content": "SYSTEM"}, {"role": "user", "content": "USER"}]
    assert body["temperature"] == 0 and body["max_tokens"] == 777
    assert body["response_format"] == {"type": "json_object"}
    assert "reasoning_effort" not in body
    assert request.headers["authorization"] == f"Bearer {SECRET}"


@respx.mock
async def test_schema_mode_sends_the_strict_json_schema_but_falls_back_without_one(http, llm_settings):
    route = respx.post(URL).respond(json=completion())
    schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
    provider = make(http, llm_settings, llm_response_format="json_schema")

    await ask(provider, schema=schema)
    assert json.loads(route.calls.last.request.content)["response_format"] == {
        "type": "json_schema", "json_schema": {"name": "paper_evidence", "strict": True, "schema": schema},
    }
    await ask(provider)  # no schema supplied: plain JSON mode
    assert json.loads(route.calls.last.request.content)["response_format"] == {"type": "json_object"}


@respx.mock
async def test_reasoning_effort_is_sent_only_when_configured(http, llm_settings):
    route = respx.post(URL).respond(json=completion())
    await ask(make(http, llm_settings, llm_reasoning_effort="low"))
    assert json.loads(route.calls.last.request.content)["reasoning_effort"] == "low"


@respx.mock
async def test_no_authorization_header_when_no_key_is_configured(http, llm_settings):
    route = respx.post(URL).respond(json=completion())
    await ask(make(http, llm_settings, llm_api_key=None))
    assert "authorization" not in route.calls.last.request.headers


def test_the_provider_refuses_to_exist_without_an_endpoint_and_model(http, settings):
    with pytest.raises(ValueError, match="LLM_BASE_URL"):
        OpenWeightLLMProvider(http, settings)


@respx.mock
async def test_missing_usage_and_model_fields_are_tolerated(http, llm_settings):
    respx.post(URL).respond(json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]})
    answer = await ask(make(http, llm_settings))
    assert (answer.model, answer.prompt_tokens, answer.completion_tokens) == ("test-model", None, None)


# --- failures: every one becomes an LLMError, none crashes ---------------------------------------------------


@respx.mock
async def test_timeout_is_an_error_and_is_not_retried(http, llm_settings):
    route = respx.post(URL).mock(side_effect=httpx.ReadTimeout("slow"))

    with pytest.raises(LLMError) as info:
        await ask(make(http, llm_settings))

    assert info.value.kind == "timeout" and route.call_count == 1


@respx.mock
async def test_rate_limit_is_retried_once_then_reported(http, llm_settings):
    route = respx.post(URL).respond(429)

    with pytest.raises(LLMError) as info:
        await ask(make(http, llm_settings))

    assert info.value.kind == "rate_limited" and route.call_count == 2


@respx.mock
async def test_a_rate_limit_that_clears_on_retry_succeeds(http, llm_settings):
    route = respx.post(URL).mock(side_effect=[httpx.Response(429, headers={"Retry-After": "0"}), httpx.Response(200, json=completion())])
    assert (await ask(make(http, llm_settings))).text == '{"ok": true}'
    assert route.call_count == 2


@respx.mock
@pytest.mark.parametrize("status", [500, 502, 503])
async def test_server_errors_are_unavailable_after_one_retry(http, llm_settings, status):
    route = respx.post(URL).respond(status)

    with pytest.raises(LLMError) as info:
        await ask(make(http, llm_settings))

    assert info.value.kind == "unavailable" and route.call_count == 2


@respx.mock
async def test_provider_unavailable_connection_failure(http, llm_settings):
    respx.post(URL).mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(LLMError) as info:
        await ask(make(http, llm_settings))
    assert info.value.kind == "unavailable"


@respx.mock
@pytest.mark.parametrize(("status", "kind"), [(401, "auth"), (403, "auth"), (400, "bad_request"), (404, "bad_request"), (422, "bad_request")])
async def test_client_errors_are_classified_and_not_retried(http, llm_settings, status, kind):
    route = respx.post(URL).respond(status, json={"error": {"message": f"details with {SECRET} inside"}})

    with pytest.raises(LLMError) as info:
        await ask(make(http, llm_settings))

    assert info.value.kind == kind and route.call_count == 1


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"<html>gateway page</html>"),
        httpx.Response(200, json={"unexpected": True}),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {}}]}),
        httpx.Response(200, json=completion(content=None)),
        httpx.Response(200, json=completion(content="")),
        httpx.Response(200, json=completion(content="   ")),
        httpx.Response(200, json=completion(content={"already": "a dict"})),
        httpx.Response(200, json=["not", "an", "object"]),
    ],
)
async def test_malformed_responses_are_bad_response_errors(http, llm_settings, response):
    respx.post(URL).mock(return_value=response)
    with pytest.raises(LLMError) as info:
        await ask(make(http, llm_settings))
    assert info.value.kind == "bad_response"


@respx.mock
async def test_an_answer_cut_off_at_the_output_limit_is_refused(http, llm_settings):
    respx.post(URL).respond(json=completion('{"half": ', finish="length"))
    with pytest.raises(LLMError, match="cut off"):
        await ask(make(http, llm_settings))


@respx.mock
async def test_errors_never_contain_the_key_the_url_or_the_prompt(http, llm_settings):
    for effect in (httpx.ReadTimeout("t"), httpx.ConnectError("c"), httpx.Response(500, text=SECRET), httpx.Response(401, text=SECRET)):
        respx.post(URL).mock(side_effect=[effect, effect])
        with pytest.raises(LLMError) as info:
            await ask(make(http, llm_settings))
        text = f"{info.value} {info.value.message}"
        assert SECRET not in text and "llm.example.test" not in text and "USER" not in text
        assert info.value.__cause__ is None  # no chained httpx error that embeds the URL


# --- reading the model's JSON ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"a": 1}', {"a": 1}),
        ('  {"a": 1}\n', {"a": 1}),
        ('```json\n{"a": 1}\n```', {"a": 1}),
        ('```\n{"a": 1}\n```', {"a": 1}),
        ("{}", {}),
        ('[{"a": 1}]', {"a": 1}),  # one object wrapped in a list
        ('[\n{"a": 1}, "", ""]', {"a": 1}),  # ... with blank padding (seen from gpt-oss)
    ],
)
def test_json_answers_are_parsed(text, expected):
    assert parse_json_object(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", "not json", '{"a": ', '{"a": 1} trailing prose', 'Sure! {"a": 1}', "[1, 2]", "42", '"text"', "null", "{'a': 1}", '{"a": 1}{"b": 2}', "[" * 5000,
     '[{"a": 1}, {"b": 2}]', '[{"a": 1}, "some prose"]', '[{"a": 1}, 3]', "[]", '[""]'],
)
def test_anything_that_is_not_exactly_one_json_object_is_rejected(text):
    with pytest.raises(LLMError) as info:
        parse_json_object(text)
    assert info.value.kind == "bad_response"


# --- settings ---------------------------------------------------------------------------------------------------


def test_the_model_is_off_unless_configured(settings):
    assert settings.llm_enabled is False
    assert settings.model_copy(update={"llm_base_url": BASE}).llm_enabled is False  # a model id is needed too
    assert settings.model_copy(update={"llm_base_url": BASE, "llm_model": "m"}).llm_enabled is True


def test_top_n_zero_turns_the_model_off(settings):
    assert settings.model_copy(update={"llm_base_url": BASE, "llm_model": "m", "evidence_llm_top_n": 0}).llm_enabled is False


def test_defaults_are_conservative(settings):
    assert settings.evidence_llm_top_n == 5
    assert settings.llm_timeout_seconds == 20 and settings.evidence_llm_time_budget_seconds == 30
    assert settings.llm_response_format == "json_object" and settings.llm_reasoning_effort is None


def make_settings(**kwargs) -> Settings:
    return Settings(_env_file=None, ncbi_email="a@b.co", **kwargs)


@pytest.mark.parametrize("url", ["http://api.example.test/v1", "ftp://x/v1", "https://", "api.example.test/v1", "file:///etc/passwd"])
def test_unsafe_or_malformed_endpoints_are_rejected(url):
    with pytest.raises(ValueError):
        make_settings(llm_base_url=url)


@pytest.mark.parametrize("url", ["http://localhost:8000/v1", "http://127.0.0.1:11434/v1", "https://api.example.test/v1"])
def test_https_or_localhost_endpoints_are_accepted(url):
    assert make_settings(llm_base_url=url).llm_base_url == url


def test_trailing_slash_is_removed_and_blank_values_mean_not_set():
    assert make_settings(llm_base_url="https://api.example.test/v1/").llm_base_url == "https://api.example.test/v1"
    cfg = make_settings(llm_base_url="  ", llm_model="", llm_api_key="")
    assert (cfg.llm_base_url, cfg.llm_model, cfg.llm_api_key) == (None, None, None)


@pytest.mark.parametrize("kwargs", [{"evidence_llm_top_n": -1}, {"evidence_llm_top_n": 51}, {"llm_timeout_seconds": 0}, {"llm_timeout_seconds": 500},
                                    {"llm_max_concurrency": 0}, {"llm_response_format": "xml"}, {"llm_reasoning_effort": "extreme"}])
def test_out_of_range_llm_settings_are_rejected(kwargs):
    with pytest.raises(ValueError):
        make_settings(**kwargs)


def test_the_api_key_is_hidden_when_settings_are_printed():
    cfg = make_settings(llm_api_key=SECRET)
    assert SECRET not in repr(cfg) and SECRET not in str(cfg)
    assert cfg.llm_api_key.get_secret_value() == SECRET


def test_llm_settings_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("NCBI_EMAIL", "a@b.co")
    monkeypatch.setenv("LLM_BASE_URL", BASE)
    monkeypatch.setenv("LLM_MODEL", "some-open-model")
    monkeypatch.setenv("EVIDENCE_LLM_TOP_N", "3")
    cfg = Settings(_env_file=None)
    assert (cfg.llm_base_url, cfg.llm_model, cfg.evidence_llm_top_n, cfg.llm_enabled) == (BASE, "some-open-model", 3, True)
