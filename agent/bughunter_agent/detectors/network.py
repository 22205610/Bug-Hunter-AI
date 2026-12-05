"""HTTP errors, failed requests (FR-20) and broken same-origin links (checked at run end)."""

import asyncio

import httpx

from bughunter_agent.actions import same_origin
from bughunter_agent.bugs import normalise_path
from bughunter_agent.detectors.base import BaseDetector, RunContext, StepContext
from bughunter_agent.models import BugCategory, Finding, Severity
from bughunter_agent.prompts import path_of

WATCHED_TYPES = {"document", "xhr", "fetch"}


def severity_for(status: int, resource_type: str) -> Severity:
    """agent-design §9: document 5xx critical, XHR 5xx high, 404 page medium, other 4xx low."""
    if status >= 500:
        return Severity.CRITICAL if resource_type == "document" else Severity.HIGH
    if status == 404 and resource_type == "document":
        return Severity.MEDIUM
    return Severity.LOW


def signature(method: str, url: str, status: int | None) -> str:
    status_class = f"{status // 100}xx" if status else "failed"
    return f"{method} {normalise_path(url)} {status_class}"


class NetworkErrorDetector(BaseDetector):
    name = "network-error"
    category = BugCategory.NETWORK

    async def on_step(self, ctx: StepContext) -> list[Finding]:
        findings: list[Finding] = []
        for r in ctx.evidence.responses:
            if r.status < 400 or r.resource_type not in WATCHED_TYPES:
                continue
            if not same_origin(r.url, ctx.base_url):
                continue
            kind = "Page" if r.resource_type == "document" else "Request"
            findings.append(
                Finding(
                    category=self.category,
                    severity=severity_for(r.status, r.resource_type),
                    title=f"{kind} returns HTTP {r.status}: {r.method} {path_of(r.url)}",
                    description=(
                        f"{r.method} {r.url} ({r.resource_type}) answered with status {r.status}."
                    ),
                    url=ctx.page_url,
                    location=r.url,
                    signature=signature("GET" if r.method == "HEAD" else r.method, r.url, r.status),
                    detector=self.name,
                    evidence={
                        "request_url": r.url,
                        "status": r.status,
                        "method": r.method,
                        "resource_type": r.resource_type,
                    },
                )
            )
        for f in ctx.evidence.failed_requests:
            if f.resource_type not in WATCHED_TYPES or not same_origin(f.url, ctx.base_url):
                continue
            if "ERR_ABORTED" in f.failure:
                continue  # the browser cancelled it (e.g. the user navigated away)
            findings.append(
                Finding(
                    category=self.category,
                    severity=Severity.HIGH if f.resource_type == "document" else Severity.MEDIUM,
                    title=f"Request failed: {f.method} {path_of(f.url)} ({f.failure})",
                    description=f"{f.method} {f.url} ({f.resource_type}) failed: {f.failure}.",
                    url=ctx.page_url,
                    location=f.url,
                    signature=signature(f.method, f.url, None),
                    detector=self.name,
                    evidence={"request_url": f.url, "failure": f.failure, "method": f.method},
                )
            )
        return findings


class BrokenLinkDetector(BaseDetector):
    """Checks every same-origin link seen during the run once, at the end (HEAD, then GET)."""

    name = "broken-link"
    category = BugCategory.NETWORK

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    async def on_run_end(self, ctx: RunContext) -> list[Finding]:
        candidates = [
            (url, page)
            for url, page in ctx.links.items()
            if same_origin(url, ctx.base_url) and url not in ctx.statuses
        ][: ctx.config.broken_link_limit]
        known_broken = [
            (url, ctx.links[url], s)
            for url, s in ctx.statuses.items()
            if s >= 400 and url in ctx.links
        ]
        client = self._client or httpx.AsyncClient(follow_redirects=True)
        semaphore = asyncio.Semaphore(5)

        async def check(url: str) -> int | None:
            async with semaphore:
                try:
                    response = await client.head(url, timeout=ctx.config.broken_link_timeout_s)
                    if response.status_code in (405, 501):
                        response = await client.get(url, timeout=ctx.config.broken_link_timeout_s)
                    return response.status_code
                except httpx.HTTPError:
                    return None

        try:
            statuses = await asyncio.gather(*(check(url) for url, _ in candidates))
        finally:
            if self._client is None:
                await client.aclose()
        broken = known_broken + [
            (url, page, status)
            for (url, page), status in zip(candidates, statuses, strict=True)
            if status is not None and status >= 400
        ]
        return [
            Finding(
                category=self.category,
                severity=Severity.MEDIUM,
                title=f"Broken link: {path_of(url)} returns HTTP {status}",
                description=f"The page {page} links to {url}, which answers with status {status}.",
                url=page,
                location=url,
                signature=signature("GET", url, status),
                detector=self.name,
                evidence={"request_url": url, "status": status, "linked_from": page},
            )
            for url, page, status in broken
        ]
