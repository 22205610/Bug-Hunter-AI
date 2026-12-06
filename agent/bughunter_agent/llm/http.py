"""Shared HTTP error mapping for REST providers."""

import time
from typing import Any

import httpx

from bughunter_agent.llm.base import (
    NonRetryableError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
    parse_retry_after,
)


async def post_json(
    client: httpx.AsyncClient,
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    timeout_s: float,
    provider: str,
) -> tuple[dict[str, Any], int]:
    """POST JSON and return (response JSON, latency in ms), mapping failures to LLM errors."""
    start = time.perf_counter()
    try:
        response = await client.post(url, json=body, headers=headers, timeout=timeout_s)
    except httpx.TimeoutException as exc:
        raise ProviderTimeoutError(f"{provider}: no answer within {timeout_s:g} s") from exc
    except httpx.TransportError as exc:
        raise ProviderUnavailableError(f"{provider}: {type(exc).__name__}: {exc}") from exc
    latency = int((time.perf_counter() - start) * 1000)
    if response.status_code == 429:
        raise RateLimitError(
            f"{provider}: rate limited (429)",
            parse_retry_after(response.headers.get("retry-after")) or _google_retry_delay(response),
        )
    if response.status_code >= 500:
        detail = _error_text(response)  # kept so a server fault can be diagnosed afterwards
        raise ProviderUnavailableError(
            f"{provider}: HTTP {response.status_code}" + (f": {detail}" if detail else "")
        )
    if response.status_code >= 400:
        raise NonRetryableError(f"{provider}: HTTP {response.status_code}: {_error_text(response)}")
    try:
        data: dict[str, Any] = response.json()
    except ValueError as exc:
        raise ProviderUnavailableError(f"{provider}: response is not JSON") from exc
    return data, latency


def _error_text(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return response.text[:200]
    error = data.get("error", data) if isinstance(data, dict) else data
    message = error.get("message", error) if isinstance(error, dict) else error
    return str(message)[:200]


def _google_retry_delay(response: httpx.Response) -> float | None:
    """Google puts the delay in error.details[].retryDelay (RetryInfo)."""
    try:
        details = response.json()["error"]["details"]
    except (ValueError, KeyError, TypeError):
        return None
    for detail in details if isinstance(details, list) else []:
        if isinstance(detail, dict) and "retryDelay" in detail:
            return parse_retry_after(str(detail["retryDelay"]))
    return None
