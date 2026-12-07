"""Measure NFR-2 on the composed stack: API latency and live-event delay during a run.

NFR-2: with a run in progress, non-run API endpoints answer with p95 < 300 ms, and live events
reach the client within 2 s.

1. Registers a user, creates a project for the demo shop and starts a run (Ollama; in CI the
   stand-in scripts/fake_ollama.py answers, so the run keeps going).
2. Once the run is ``running``: opens its WebSocket (GET /api/ws/runs/{id}) and, for
   ``--seconds``, sends GET requests to the read endpoints from ``--threads`` threads.
3. Checks that the run was still running at the end (otherwise the numbers say nothing about
   NFR-2), cancels it and waits for the socket to close.
4. Prints per-endpoint and overall p50/p95/max, and the delay of every live event (its ``ts``,
   set when the worker stored it, to its arrival). Exits 1 if NFR-2 is not met.

Standard library only (like smoke_run.py):  python scripts/measure_latency.py --seconds 20
"""

import argparse
import base64
import json
import math
import os
import secrets
import socket
import statistics
import struct
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from smoke_run import API, FINAL, TARGET, Client

P95_LIMIT_MS = 300.0  # NFR-2
EVENT_LIMIT_MS = 2000.0  # NFR-2
ORIGIN = "http://localhost:3000"  # an allowed origin (CORS_ORIGINS); the handshake checks it


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile (no interpolation): the value p% of samples are at or below."""
    if not values:
        return math.nan
    ordered = sorted(values)
    return ordered[max(0, math.ceil(pct / 100 * len(ordered)) - 1)]


def summary(values: list[float]) -> dict[str, float]:
    return {
        "n": len(values),
        "p50": round(statistics.median(values), 1) if values else math.nan,
        "p95": round(percentile(values, 95), 1),
        "max": round(max(values), 1) if values else math.nan,
    }


# --- a minimal WebSocket client (RFC 6455): enough to read a run's events ------------------


def handshake(host: str, port: int, path: str, cookie: str) -> socket.socket:
    sock = socket.create_connection((host, port), timeout=30)
    key = base64.b64encode(os.urandom(16)).decode()
    request = (
        f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
        f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
        f"Origin: {ORIGIN}\r\nCookie: {cookie}\r\n\r\n"
    )
    sock.sendall(request.encode())
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(1024)
        if not chunk:
            raise ConnectionError("the server closed the connection during the handshake")
        head += chunk
    status = head.split(b"\r\n", 1)[0]
    if b" 101 " not in status:
        raise ConnectionError(f"handshake refused: {status.decode(errors='replace')}")
    return sock


def read_exact(sock: socket.socket, n: int) -> bytes:
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("connection closed")
        data += chunk
    return data


def read_frame(sock: socket.socket) -> tuple[int, bytes]:
    """One frame from the server (never masked): (opcode, payload)."""
    first, second = read_exact(sock, 2)
    length = second & 0x7F
    if length == 126:
        length = struct.unpack("!H", read_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", read_exact(sock, 8))[0]
    return first & 0x0F, read_exact(sock, length)


def frame(opcode: int, payload: bytes) -> bytes:
    """A client frame (always masked), FIN set; payloads here are short control frames."""
    mask = os.urandom(4)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return bytes([0x80 | opcode, 0x80 | len(payload)]) + mask + masked


def event_delay_ms(event: dict[str, Any], received: float) -> float:
    return (received - datetime.fromisoformat(event["ts"]).timestamp()) * 1000


@dataclass
class LiveEvents:
    """Reads a run's socket in a thread; keeps the delay of each event sent live."""

    sock: socket.socket
    delays_ms: list[float] = field(default_factory=list)
    replayed: int = 0
    close_code: int | None = None
    error: str | None = None

    def __post_init__(self) -> None:
        self.opened = time.time()
        self.thread = threading.Thread(target=self._read, daemon=True)

    def _read(self) -> None:
        try:
            while True:
                opcode, payload = read_frame(self.sock)
                received = time.time()
                if opcode == 0x1:  # text: one event
                    event = json.loads(payload)
                    if datetime.fromisoformat(event["ts"]).timestamp() < self.opened:
                        self.replayed += 1  # stored before we connected: not a live delay
                    else:
                        self.delays_ms.append(event_delay_ms(event, received))
                elif opcode == 0x9:  # ping
                    self.sock.sendall(frame(0xA, payload))
                elif opcode == 0x8:  # close
                    self.close_code = struct.unpack("!H", payload[:2])[0] if payload else 1005
                    return
        except (OSError, ValueError) as exc:
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            self.sock.close()


# --- load ---------------------------------------------------------------------------------


def hammer(
    client: Client, paths: list[str], until: float, record: Callable[[str, float], None]
) -> None:
    i = 0
    while time.monotonic() < until:
        path = paths[i % len(paths)]
        start = time.perf_counter()
        status, _ = client.call("GET", path)
        elapsed = (time.perf_counter() - start) * 1000
        if status != 200:
            raise RuntimeError(f"GET {path} returned {status}")
        record(path, elapsed)
        i += 1


def label(path: str, project: str, run: str) -> str:
    return path.replace(project, "{projectId}").replace(run, "{runId}")


def evaluate(latency: dict[str, float], events: dict[str, float]) -> list[str]:
    problems = []
    if not latency["p95"] < P95_LIMIT_MS:
        problems.append(f"API p95 {latency['p95']} ms is not below {P95_LIMIT_MS:g} ms")
    if events["n"] < 3:
        problems.append(f"only {events['n']} live events arrived; expected at least 3")
    elif not events["max"] <= EVENT_LIMIT_MS:
        problems.append(f"a live event took {events['max']} ms; the limit is {EVENT_LIMIT_MS:g}")
    return problems


def wait_for_status(client: Client, run_id: str, wanted: set[str], limit_s: float) -> str:
    deadline = time.monotonic() + limit_s
    while True:
        _, run = client.call("GET", f"/api/runs/{run_id}")
        if run["status"] in wanted or time.monotonic() > deadline:
            return str(run["status"])
        time.sleep(0.5)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - needs the running stack
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seconds", type=float, default=20.0, help="how long to send requests")
    parser.add_argument("--threads", type=int, default=4, help="parallel API clients")
    parser.add_argument("--json", help="also write the results to this file")
    args = parser.parse_args(argv)

    client = Client(API)
    email = f"latency-{uuid.uuid4().hex[:8]}@example.com"
    password = secrets.token_urlsafe(16)  # a throwaway account
    status, _ = client.call("POST", "/api/auth/register", {"email": email, "password": password})
    if status != 201:
        print(f"FAIL: registering returned {status}")
        return 1
    _, project = client.call("POST", "/api/projects", {"name": "Latency", "base_url": TARGET})
    pid = project["id"]
    client.call("POST", f"/api/projects/{pid}/consent", {"confirmed": True})
    config = {"max_steps": 100, "max_duration_s": 900, "llm_provider": "ollama"}
    status, run = client.call("POST", f"/api/projects/{pid}/runs", config)
    if status != 202:
        print(f"FAIL: starting the run returned {status}: {run}")
        return 1
    rid = run["id"]
    if wait_for_status(client, rid, {"running"} | FINAL, 120) != "running":
        print("FAIL: the run never started")
        return 1
    time.sleep(3)  # let the run take its first steps, so the measurement sees real work

    api = urlparse(API)
    cookie = "; ".join(f"{c.name}={c.value}" for c in client.jar if c.name == "access_token")
    live = LiveEvents(
        handshake(api.hostname or "localhost", api.port or 80, f"/api/ws/runs/{rid}", cookie)
    )
    live.thread.start()

    paths = [
        "/api/auth/me",
        "/api/projects",
        f"/api/projects/{pid}",
        f"/api/projects/{pid}/runs",
        f"/api/runs/{rid}",
        f"/api/runs/{rid}/steps",
        f"/api/runs/{rid}/events",
        f"/api/runs/{rid}/bugs",
    ]
    samples: dict[str, list[float]] = {}
    lock = threading.Lock()

    def record(path: str, ms: float) -> None:
        with lock:
            samples.setdefault(label(path, pid, rid), []).append(ms)

    until = time.monotonic() + args.seconds
    workers = [
        threading.Thread(target=hammer, args=(client, paths[i:] + paths[:i], until, record))
        for i in range(args.threads)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    still_running = wait_for_status(client, rid, set(), 0) == "running"
    client.call("POST", f"/api/runs/{rid}/cancel")
    final = wait_for_status(client, rid, FINAL, 60)
    live.thread.join(timeout=30)

    everything = [ms for values in samples.values() for ms in values]
    result = {
        "seconds": args.seconds,
        "threads": args.threads,
        "requests_per_second": round(len(everything) / args.seconds, 1),
        "api": summary(everything),
        "endpoints": {path: summary(values) for path, values in sorted(samples.items())},
        "live_events": summary(live.delays_ms),
        "replayed_events": live.replayed,
        "socket_close_code": live.close_code,
        "run_final_status": final,
    }
    print(json.dumps(result, indent=2))
    if args.json:
        with open(args.json, "w") as out:
            json.dump(result, out, indent=2)

    problems = evaluate(result["api"], result["live_events"])
    if not still_running:
        problems.append("the run ended before the measurement did; the numbers do not count")
    if live.error:
        problems.append(f"the WebSocket failed: {live.error}")
    for problem in problems:
        print(f"FAIL: {problem}")
    if not problems:
        api, live_events = result["api"], result["live_events"]
        print(f"OK: NFR-2 met (API p95 {api['p95']} ms, live events max {live_events['max']} ms)")
    return 1 if problems else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
