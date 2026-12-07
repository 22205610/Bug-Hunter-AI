"""Tests for scripts/fake_ollama.py and the parts of scripts/measure_latency.py that do not need
the running stack (its end-to-end use is the CI compose job)."""

import json
import socket
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fake_ollama
import measure_latency as ml

# --- fake_ollama ---------------------------------------------------------------------------


def test_plan_requests_get_scrolls_that_alternate() -> None:
    first, second = (json.loads(fake_ollama.reply({})["message"]["content"]) for _ in range(2))
    assert {first["direction"], second["direction"]} == {"down", "up"}
    assert first["type"] == second["type"] == "scroll"


def test_judge_requests_get_no_findings() -> None:
    request = {"format": {"properties": {"findings": {"type": "array"}}}}
    assert json.loads(fake_ollama.reply(request)["message"]["content"]) == {"findings": []}


@pytest.fixture
def server() -> Iterator[str]:
    srv = fake_ollama.serve("127.0.0.1", 0, delay_s=0.05)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def post(url: str, body: bytes) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, method="POST")  # noqa: S310 (local test)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310  # nosec B310
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""


def test_the_server_answers_like_ollama_after_its_delay(server: str) -> None:
    start = time.perf_counter()
    status, body = post(server + "/api/chat", json.dumps({"model": "m"}).encode())
    assert status == 200
    assert time.perf_counter() - start >= 0.05
    data = json.loads(body)
    assert data["done"] is True
    assert data["model"] == "m"
    assert json.loads(data["message"]["content"])["type"] == "scroll"


def test_the_server_refuses_other_paths_and_bad_json(server: str) -> None:
    assert post(server + "/api/generate", b"{}")[0] == 404
    assert post(server + "/api/chat", b"{nope")[0] == 400


def test_the_agent_provider_accepts_its_answers(server: str) -> None:
    """The real Ollama provider parses what the fake sends (skipped where the agent package is
    not installed, as in the docs CI job; the compose job then uses it for real)."""
    import asyncio

    pytest.importorskip("bughunter_agent")
    from bughunter_agent.llm.base import LLMRequest, Message
    from bughunter_agent.llm.ollama import OllamaProvider

    async def ask() -> str:
        provider = OllamaProvider(server, "fake")
        try:
            response = await provider.complete(
                LLMRequest(system="s", messages=(Message("user", "u"),))
            )
        finally:
            await provider.aclose()
        return response.text

    assert json.loads(asyncio.run(ask()))["type"] == "scroll"


# --- measure_latency: statistics and thresholds -----------------------------------------------


def test_percentile_is_nearest_rank() -> None:
    values = [float(v) for v in range(1, 101)]
    assert ml.percentile(values, 95) == 95.0
    assert ml.percentile([5.0], 95) == 5.0
    assert ml.percentile([3.0, 1.0, 2.0], 50) == 2.0
    assert str(ml.percentile([], 95)) == "nan"


def test_summary() -> None:
    assert ml.summary([1.0, 2.0, 3.0, 100.0]) == {"n": 4, "p50": 2.5, "p95": 100.0, "max": 100.0}


@pytest.mark.parametrize(
    ("p95", "events", "problems"),
    [
        (20.0, {"n": 5, "max": 50.0}, []),
        (300.0, {"n": 5, "max": 50.0}, ["API p95 300.0 ms is not below 300 ms"]),
        (20.0, {"n": 2, "max": 50.0}, ["only 2 live events arrived; expected at least 3"]),
        (20.0, {"n": 5, "max": 2001.0}, ["a live event took 2001.0 ms; the limit is 2000"]),
    ],
)
def test_evaluate_applies_nfr_2(p95: float, events: dict[str, float], problems: list[str]) -> None:
    assert ml.evaluate({"p95": p95}, events) == problems


def test_label_names_the_endpoint_not_the_ids() -> None:
    assert ml.label("/api/projects/p1/runs", "p1", "r1") == "/api/projects/{projectId}/runs"
    assert ml.label("/api/runs/r1/bugs", "p1", "r1") == "/api/runs/{runId}/bugs"


def test_event_delay_uses_the_event_timestamp() -> None:
    ts = datetime(2026, 12, 7, 12, 0, 0, tzinfo=UTC)
    event = {"ts": ts.isoformat().replace("+00:00", "Z")}
    assert ml.event_delay_ms(
        event, (ts + timedelta(milliseconds=250)).timestamp()
    ) == pytest.approx(250)


# --- measure_latency: the WebSocket client ----------------------------------------------------


def server_frame(opcode: int, payload: bytes) -> bytes:
    """A server frame (unmasked), with the 16- or 64-bit length forms when needed."""
    head = bytes([0x80 | opcode])
    if len(payload) < 126:
        head += bytes([len(payload)])
    elif len(payload) < 1 << 16:
        head += bytes([126]) + struct.pack("!H", len(payload))
    else:
        head += bytes([127]) + struct.pack("!Q", len(payload))
    return head + payload


def unmask(data: bytes) -> tuple[int, bytes]:
    opcode, length, mask = data[0] & 0x0F, data[1] & 0x7F, data[2:6]
    return opcode, bytes(b ^ mask[i % 4] for i, b in enumerate(data[6 : 6 + length]))


@pytest.mark.parametrize("size", [5, 300, 70_000])
def test_frames_of_every_length_are_read(size: int) -> None:
    ours, theirs = socket.socketpair()
    payload = b"x" * size
    threading.Thread(target=theirs.sendall, args=(server_frame(0x1, payload),)).start()
    assert ml.read_frame(ours) == (0x1, payload)
    ours.close()
    theirs.close()


def test_client_frames_are_masked() -> None:
    data = ml.frame(0xA, b"ping")
    assert data[1] & 0x80
    assert unmask(data) == (0xA, b"ping")


def test_live_events_are_timed_replays_counted_pings_answered_and_close_read() -> None:
    ours, theirs = socket.socketpair()
    live = ml.LiveEvents(ours)
    old = {"ts": "2020-01-01T00:00:00Z", "seq": 1}
    new = {"ts": datetime.now(UTC).isoformat(), "seq": 2}
    theirs.sendall(
        server_frame(0x1, json.dumps(old).encode())
        + server_frame(0x9, b"hb")
        + server_frame(0x1, json.dumps(new).encode())
        + server_frame(0x8, struct.pack("!H", 1000))
    )
    live.thread.start()
    live.thread.join(timeout=5)
    assert live.replayed == 1
    assert len(live.delays_ms) == 1
    assert 0 <= live.delays_ms[0] < 1000
    assert live.close_code == 1000
    assert live.error is None
    assert unmask(theirs.recv(64)) == (0xA, b"hb")  # the pong
    theirs.close()


def test_a_connection_that_drops_is_reported() -> None:
    ours, theirs = socket.socketpair()
    live = ml.LiveEvents(ours)
    theirs.close()
    live.thread.start()
    live.thread.join(timeout=5)
    assert live.error == "ConnectionError: connection closed"


@pytest.fixture
def ws_server() -> Iterator[tuple[int, list[bytes], list[bytes]]]:
    """A one-shot server that records the handshake and answers with the next reply."""
    listener = socket.create_server(("127.0.0.1", 0))
    requests: list[bytes] = []
    replies: list[bytes] = []

    def serve() -> None:
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            requests.append(conn.recv(4096))
            if replies:
                conn.sendall(replies.pop(0))
            conn.close()

    threading.Thread(target=serve, daemon=True).start()
    yield listener.getsockname()[1], requests, replies
    listener.close()


def test_the_handshake_sends_origin_and_cookie(
    ws_server: tuple[int, list[bytes], list[bytes]],
) -> None:
    port, requests, replies = ws_server
    replies.append(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\r\n")
    ml.handshake("127.0.0.1", port, "/api/ws/runs/r1", "access_token=t").close()
    sent = requests[0].decode()
    assert sent.startswith("GET /api/ws/runs/r1 HTTP/1.1\r\n")
    assert f"Origin: {ml.ORIGIN}\r\n" in sent
    assert "Cookie: access_token=t\r\n" in sent


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (b"HTTP/1.1 403 Forbidden\r\n\r\n", "handshake refused: HTTP/1.1 403 Forbidden"),
        (b"", "the server closed the connection during the handshake"),
    ],
)
def test_a_refused_handshake_is_an_error(
    ws_server: tuple[int, list[bytes], list[bytes]], reply: bytes, message: str
) -> None:
    port, _, replies = ws_server
    replies.append(reply)
    with pytest.raises(ConnectionError, match=message):
        ml.handshake("127.0.0.1", port, "/x", "")
