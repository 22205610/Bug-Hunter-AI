"""LLM providers (mocked HTTP) and the resilience chain (fake clock), FR-17 and FR-18."""

import base64
import dataclasses
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from bughunter_agent.llm.base import (
    DegenerateOutputError,
    LLMError,
    LLMRequest,
    Message,
    NonRetryableError,
    ProviderChainError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
    image_mime,
    parse_retry_after,
)
from bughunter_agent.llm.chain import ProviderChain
from bughunter_agent.llm.fake import ScriptedProvider
from bughunter_agent.llm.gemini import GeminiProvider
from bughunter_agent.llm.ollama import OllamaProvider

JPEG = b"\xff\xd8\xff\xe0fake-jpeg"
PNG = b"\x89PNG\r\n\x1a\nfake"
REQUEST = LLMRequest(
    system="You are a tester.",
    messages=(
        Message("user", "Observe this", (JPEG,)),
        Message("assistant", "{}"),
        Message("user", "Fix it"),
    ),
    json_schema={"type": "object"},
    temperature=0.2,
)

Handler = Callable[[httpx.Request], httpx.Response]


def client(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# --------------------------------------------------------------------------- helpers


def test_image_mime() -> None:
    assert image_mime(JPEG) == "image/jpeg"
    assert image_mime(PNG) == "image/png"
    assert image_mime(b"RIFF\x00\x00\x00\x00WEBPxx") == "image/webp"
    with pytest.raises(ValueError, match="unsupported image"):
        image_mime(b"GIF89a")


@pytest.mark.parametrize(
    ("value", "seconds"), [("17s", 17.0), ("2.5", 2.5), (None, None), ("soon", None), ("-3", 0.0)]
)
def test_parse_retry_after(value: str | None, seconds: float | None) -> None:
    assert parse_retry_after(value) == seconds


# --------------------------------------------------------------------------- Gemini


async def test_gemini_request_and_response() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers["x-goog-api-key"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": '{"type":'}, {"text": ' "back"}'}]}}
                ],
                "usageMetadata": {"promptTokenCount": 1200, "candidatesTokenCount": 30},
            },
        )

    provider = GeminiProvider("secret-key", "gemini-test", client=client(handler))
    response = await provider.complete(REQUEST)
    assert response.text == '{"type": "back"}'
    assert (response.input_tokens, response.output_tokens) == (1200, 30)
    assert response.provider == "gemini:gemini-test"
    assert seen["url"].endswith("/v1beta/models/gemini-test:generateContent")
    assert seen["key"] == "secret-key"
    body = seen["body"]
    assert body["systemInstruction"] == {"parts": [{"text": "You are a tester."}]}
    assert [c["role"] for c in body["contents"]] == ["user", "model", "user"]
    image = body["contents"][0]["parts"][1]["inlineData"]
    assert image["mimeType"] == "image/jpeg"
    assert base64.b64decode(image["data"]) == JPEG
    assert body["generationConfig"] == {"temperature": 0.2, "responseMimeType": "application/json"}


def test_gemini_needs_a_key() -> None:
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiProvider("")


@pytest.mark.parametrize(
    ("response", "error", "retry_after"),
    [
        (httpx.Response(429, headers={"retry-after": "7"}), RateLimitError, 7.0),
        (
            httpx.Response(
                429, json={"error": {"details": [{"@type": "RetryInfo", "retryDelay": "17s"}]}}
            ),
            RateLimitError,
            17.0,
        ),
        (httpx.Response(503, text="overloaded"), ProviderUnavailableError, None),
        (
            httpx.Response(400, json={"error": {"message": "API key not valid"}}),
            NonRetryableError,
            None,
        ),
        (
            httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}),
            ProviderUnavailableError,
            None,
        ),
        (httpx.Response(200, text="<html>"), ProviderUnavailableError, None),
    ],
)
async def test_gemini_errors(
    response: httpx.Response, error: type[LLMError], retry_after: float | None
) -> None:
    provider = GeminiProvider("k", client=client(lambda _: response))
    with pytest.raises(error) as info:
        await provider.complete(REQUEST)
    if retry_after is not None:
        assert isinstance(info.value, RateLimitError)
        assert info.value.retry_after == retry_after
    if error is NonRetryableError:
        assert "API key not valid" in str(info.value)
        assert info.value.retryable is False


# --------------------------------------------------------------------------- Ollama


async def test_ollama_request_and_response() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "message": {"role": "assistant", "content": '{"type": "back"}'},
                "prompt_eval_count": 900,
                "eval_count": 12,
            },
        )

    provider = OllamaProvider("http://ollama.test:11434/", "gemma3:4b", client=client(handler))
    response = await provider.complete(REQUEST)
    assert response.text == '{"type": "back"}'
    assert (response.input_tokens, response.output_tokens) == (900, 12)
    assert seen["url"] == "http://ollama.test:11434/api/chat"
    body = seen["body"]
    assert body["model"] == "gemma3:4b"
    assert body["stream"] is False
    assert body["format"] == {"type": "object"}
    assert body["options"] == {"temperature": 0.2, "num_ctx": 8192}
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "user"]
    assert base64.b64decode(body["messages"][1]["images"][0]) == JPEG
    assert "images" not in body["messages"][2]


async def test_ollama_errors() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderUnavailableError, match="ConnectError"):
        await OllamaProvider(client=client(refuse)).complete(REQUEST)
    with pytest.raises(ProviderTimeoutError, match="no answer within 5 s"):
        await OllamaProvider(timeout_s=5, client=client(slow)).complete(REQUEST)
    missing = httpx.Response(404, json={"error": "model 'x' not found"})
    with pytest.raises(NonRetryableError, match="ollama pull gemma3:4b"):
        await OllamaProvider(client=client(lambda _: missing)).complete(REQUEST)
    bad = httpx.Response(400, json={"error": "invalid format"})
    with pytest.raises(NonRetryableError, match="invalid format"):
        await OllamaProvider(client=client(lambda _: bad)).complete(REQUEST)
    odd = httpx.Response(200, json={"done": True})
    with pytest.raises(ProviderUnavailableError, match="unexpected answer"):
        await OllamaProvider(client=client(lambda _: odd)).complete(REQUEST)


# --------------------------------------------------------------------------- scripted provider


async def test_scripted_provider() -> None:
    provider = ScriptedProvider(["a", {"type": "back"}, ValueError("boom"), lambda r: r.system])
    assert (await provider.complete(REQUEST)).text == "a"
    assert json.loads((await provider.complete(REQUEST)).text) == {"type": "back"}
    with pytest.raises(ValueError, match="boom"):
        await provider.complete(REQUEST)
    assert (await provider.complete(REQUEST)).text == "You are a tester."
    assert json.loads((await provider.complete(REQUEST)).text)["type"] == "finish"
    assert len(provider.requests) == 5


# --------------------------------------------------------------------------- chain


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def chain(*providers: ScriptedProvider, t: FakeTime, **kw: Any) -> ProviderChain:
    return ProviderChain(list(providers), sleep=t.sleep, clock=t.clock, jitter=lambda: 1.0, **kw)


async def test_retries_with_exponential_backoff_then_succeeds() -> None:
    t = FakeTime()
    primary = ScriptedProvider(
        [ProviderUnavailableError("503"), ProviderTimeoutError("slow"), "ok"], name="primary"
    )
    c = chain(primary, t=t)
    assert (await c.complete(REQUEST)).text == "ok"
    assert t.sleeps == [1.0, 2.0]
    assert (c.stats.attempts, c.stats.retries, c.stats.fallbacks) == (3, 2, 0)


async def test_backoff_is_capped_and_jittered() -> None:
    c = ProviderChain([ScriptedProvider()], max_delay=20, jitter=lambda: 0.5)
    assert [c.backoff(n, None) for n in (1, 2, 3, 6, 10)] == [0.5, 1.0, 2.0, 10.0, 10.0]
    assert c.backoff(1, 7.0) == 7.0  # Retry-After wins
    assert c.backoff(1, 45.0) is None  # too long: fall back instead of stalling


async def test_falls_back_after_three_failed_attempts() -> None:
    t = FakeTime()
    primary = ScriptedProvider([RateLimitError("429")] * 3, name="gemini")
    fallback = ScriptedProvider(["from ollama"], name="ollama")
    c = chain(primary, fallback, t=t)
    response = await c.complete(REQUEST)
    assert (response.text, response.provider) == ("from ollama", "ollama")
    assert len(primary.requests) == 3
    assert t.sleeps == [1.0, 2.0]
    assert c.stats.fallbacks == 1
    assert c.stats.by_provider == {"ollama": 1}


async def test_long_retry_after_falls_back_immediately() -> None:
    t = FakeTime()
    primary = ScriptedProvider([RateLimitError("quota", retry_after=60)], name="gemini")
    fallback = ScriptedProvider(["ok"], name="ollama")
    assert (await chain(primary, fallback, t=t).complete(REQUEST)).text == "ok"
    assert len(primary.requests) == 1
    assert t.sleeps == []


async def test_non_retryable_error_disables_the_provider_for_the_run() -> None:
    t = FakeTime()
    primary = ScriptedProvider([NonRetryableError("401 bad key")], name="gemini", then="never")
    fallback = ScriptedProvider(name="ollama", then="ok")
    c = chain(primary, fallback, t=t)
    for _ in range(3):
        assert (await c.complete(REQUEST)).text == "ok"
    assert len(primary.requests) == 1  # never asked again
    assert t.sleeps == []


async def test_circuit_breaker_skips_a_failing_provider_then_tries_again() -> None:
    t = FakeTime()
    primary = ScriptedProvider(name="gemini", then=ProviderUnavailableError("503"))
    fallback = ScriptedProvider(name="ollama", then="ok")
    c = chain(primary, fallback, t=t, max_attempts=1, breaker_threshold=3, breaker_cooldown=60)
    for _ in range(5):
        await c.complete(REQUEST)
    assert len(primary.requests) == 3  # calls 4 and 5 skip it
    t.now += 61
    await c.complete(REQUEST)
    assert len(primary.requests) == 4  # half-open: tried again after the cool-down


async def test_success_resets_the_failure_count() -> None:
    t = FakeTime()
    primary = ScriptedProvider(
        [
            ProviderUnavailableError("x"),
            "ok",
            ProviderUnavailableError("x"),
            ProviderUnavailableError("x"),
            "ok",
        ],
        name="p",
    )
    fallback = ScriptedProvider(name="f", then="fb")
    c = chain(primary, fallback, t=t, max_attempts=1, breaker_threshold=3)
    assert [(await c.complete(REQUEST)).text for _ in range(5)] == ["fb", "ok", "fb", "fb", "ok"]


async def test_all_providers_failing_raises_chain_error() -> None:
    t = FakeTime()
    primary = ScriptedProvider(name="gemini", then=ProviderUnavailableError("503"))
    fallback = ScriptedProvider(name="ollama", then=ProviderUnavailableError("refused"))
    c = chain(primary, fallback, t=t)
    with pytest.raises(ProviderChainError) as info:
        await c.complete(REQUEST)
    assert set(info.value.failures) == {"gemini", "ollama"}
    assert "all LLM providers failed" in str(info.value)
    assert c.stats.failures == {"gemini": 1, "ollama": 1}


def test_chain_needs_a_provider() -> None:
    with pytest.raises(ValueError, match="at least one"):
        ProviderChain([])


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (
            httpx.Response(500, json={"error": "model runner stopped"}),
            "HTTP 500: model runner stopped",
        ),
        (httpx.Response(503, text="overloaded"), "HTTP 503: overloaded"),
        (httpx.Response(502), "HTTP 502"),
    ],
)
async def test_a_server_error_keeps_its_reason(response: httpx.Response, expected: str) -> None:
    provider = GeminiProvider("k", client=client(lambda _: response))
    with pytest.raises(ProviderUnavailableError) as info:
        await provider.complete(REQUEST)
    assert str(info.value).endswith(expected)


async def test_an_output_limit_goes_to_ollama_but_not_to_gemini() -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "{}"}})

    limited = dataclasses.replace(REQUEST, max_output_tokens=512)
    await OllamaProvider("http://o.test", "m", client=client(handler)).complete(limited)
    assert bodies[0]["options"] == {"temperature": 0.2, "num_ctx": 8192, "num_predict": 512}
    gemini = GeminiProvider("k", client=client(handler)).build_body(limited)
    assert gemini["generationConfig"] == {
        "temperature": 0.2,
        "responseMimeType": "application/json",
    }  # thinking tokens count against Gemini's limit: not passed on until measured


async def test_gemini_waits_for_its_limiter_before_each_request() -> None:
    order: list[str] = []

    class Recorder:
        async def acquire(self) -> None:
            order.append("acquire")

    def handler(request: httpx.Request) -> httpx.Response:
        order.append("request")
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})

    provider = GeminiProvider("k", client=client(handler))
    assert provider.limiter is not None
    assert provider.limiter.limit == 14  # the free tier allows 15 per minute
    provider.limiter = Recorder()  # type: ignore[assignment]
    await provider.complete(REQUEST)
    await provider.complete(REQUEST)
    assert order == ["acquire", "request", "acquire", "request"]


REPEAT_LIMIT = {"error": "prediction aborted, token repeat limit reached"}


async def test_ollama_reports_a_looping_answer_as_degenerate_output() -> None:
    provider = OllamaProvider(
        "http://o.test", "m", client=client(lambda _: httpx.Response(500, json=REPEAT_LIMIT))
    )
    with pytest.raises(DegenerateOutputError, match="token repeat limit reached"):
        await provider.complete(REQUEST)


async def test_other_ollama_server_errors_stay_unavailable() -> None:
    provider = OllamaProvider(
        "http://o.test", "m", client=client(lambda _: httpx.Response(500, json={"error": "oom"}))
    )
    with pytest.raises(ProviderUnavailableError):
        await provider.complete(REQUEST)


async def test_the_chain_passes_degenerate_output_on_without_retry_or_penalty() -> None:
    t = FakeTime()
    looping = DegenerateOutputError("token repeat limit reached")
    primary = ScriptedProvider([looping] * 5 + ["fine"], name="ollama")
    fallback = ScriptedProvider(["from fallback"], name="other")
    c = chain(primary, fallback, t=t)
    for _ in range(5):  # more than the breaker threshold: the provider is healthy
        with pytest.raises(DegenerateOutputError):
            await c.complete(REQUEST)
    assert len(primary.requests) == 5  # no identical retries
    assert t.sleeps == []
    assert fallback.requests == []  # a bad answer is not a reason to switch provider
    assert (await c.complete(REQUEST)).text == "fine"  # not disabled, circuit not open
