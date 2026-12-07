"""End-to-end smoke test of a test run in the composed stack (CI ``compose`` job).

Registers a user, creates a project for the demo shop, confirms consent, starts a short run and
waits for its final status. It proves the whole pipeline: API -> PostgreSQL -> ARQ queue ->
worker -> Chromium -> demo shop -> PostgreSQL. CI has no LLM; it runs scripts/fake_ollama.py as
a stand-in, so the run ends ``completed``. Without any LLM it ends ``failed`` ("no LLM
available") after its first step, which opens the start page without the LLM. Both pass: what
must hold is that the worker picked the run up, recorded at least one step and finished it.

Standard library only, so it runs on a bare CI runner:  python scripts/smoke_run.py
"""

import http.cookiejar
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

API = "http://localhost:8000"
TARGET = "http://demo-site:8080"  # as the worker container sees the demo shop
FINAL = {"completed", "failed", "cancelled", "timed_out"}


class Client:
    def __init__(self, base: str) -> None:
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def csrf(self) -> str:
        return next((c.value or "" for c in self.jar if c.name == "csrf_token"), "")

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method)  # noqa: S310
        request.add_header("Content-Type", "application/json")
        request.add_header("X-CSRF-Token", self.csrf())
        try:
            with self.opener.open(request, timeout=30) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"null")

    def raw(self, path: str) -> tuple[int, str, bytes]:
        """GET a non-JSON resource: status, content type, body."""
        try:
            with self.opener.open(self.base + path, timeout=60) as response:
                return response.status, response.headers.get_content_type(), response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, "", b""


def expect(ok: bool, message: str) -> None:
    if not ok:
        print(f"FAIL: {message}")
        sys.exit(1)


def main(wait_s: float = 300.0) -> None:
    client = Client(API)
    email = f"smoke-{uuid.uuid4().hex[:8]}@example.com"
    password = secrets.token_urlsafe(16)  # a throwaway account; no fixed secret in the repo
    status, _ = client.call("POST", "/api/auth/register", {"email": email, "password": password})
    expect(status == 201, f"register returned {status}")
    status, project = client.call(
        "POST", "/api/projects", {"name": "Demo shop", "base_url": TARGET}
    )
    expect(status == 201, f"create project returned {status}")
    runs = f"/api/projects/{project['id']}/runs"

    status, _ = client.call("POST", runs, {"max_steps": 3, "max_duration_s": 120})
    expect(status == 409, f"a run without consent returned {status}, not 409")
    status, _ = client.call("POST", f"/api/projects/{project['id']}/consent", {"confirmed": True})
    expect(status == 200, f"consent returned {status}")

    status, run = client.call(
        "POST", runs, {"max_steps": 3, "max_duration_s": 120, "llm_provider": "ollama"}
    )
    expect(status == 202 and run["status"] == "queued", f"start returned {status}: {run}")
    print(f"run {run['id']} queued")
    deadline = time.monotonic() + wait_s
    seen = run["status"]
    while run["status"] not in FINAL:
        expect(time.monotonic() < deadline, f"run still {run['status']} after {wait_s:.0f} s")
        time.sleep(1)
        _, run = client.call("GET", f"/api/runs/{run['id']}")
        if run["status"] != seen:
            seen = run["status"]
            print(f"  {seen}")
    print(json.dumps({k: run[k] for k in ("status", "error", "stats")}))
    expect(run["started_at"] is not None, "the worker never started the run")
    expect(run["stats"]["steps"] >= 1, "no step was recorded")
    status, _ = client.call("POST", f"/api/runs/{run['id']}/cancel")
    expect(status == 409, f"cancelling a finished run returned {status}, not 409")
    check_results(client, run)
    print("OK: the run went through the worker and finished; its results are served")


def check_results(client: Client, run: dict[str, Any]) -> None:
    """What the run left behind is readable through the API (step 5 endpoints)."""
    base = f"/api/runs/{run['id']}"
    _, events = client.call("GET", f"{base}/events")
    seqs = [e["seq"] for e in events]
    expect(seqs == list(range(1, len(seqs) + 1)), f"event log has gaps: {seqs}")
    expect(events[-1]["type"] == "run.finished", "the event log does not end the run")
    _, steps = client.call("GET", f"{base}/steps")
    expect(steps["total"] == run["stats"]["steps"], "step count differs from the run's")
    shot = steps["items"][0]["screenshot_id"]
    expect(shot is not None, "step 1 has no screenshot")
    status, kind, image = client.raw(f"/api/screenshots/{shot}")
    expect(status == 200 and kind == "image/jpeg" and image[:2] == b"\xff\xd8", "screenshot")
    _, bugs = client.call("GET", f"{base}/bugs")
    expect(sum(bugs["counts"].values()) == run["stats"]["bugs"], "bug counts differ")
    for fmt, magic in (("html", b"<!DOCTYPE html>"), ("pdf", b"%PDF-")):
        status, _, body = client.raw(f"{base}/report?format={fmt}")
        expect(status == 200 and body.startswith(magic), f"{fmt} report: HTTP {status}")
    print(f"  {len(events)} events, {steps['total']} steps, {len(bugs['items'])} bugs, reports ok")


if __name__ == "__main__":
    main()
