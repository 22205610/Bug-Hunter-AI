"""A stand-in for Ollama's ``/api/chat`` with no model behind it (CI, latency measurement).

CI has no LLM, so without this a run fails right after its first step. This server answers
every chat request with a valid action after a fixed delay, like a slow local model would:
it scrolls down and up in turn (an action that may repeat), so a run keeps going until its
step limit and can be measured while it is in progress (scripts/measure_latency.py).

It goes through the real Ollama provider, its HTTP client and JSON parsing; nothing in the
product knows it is not Ollama. Standard library only:

    python scripts/fake_ollama.py --host 0.0.0.0 --port 11434 --delay 1.0
"""

import argparse
import itertools
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

DIRECTIONS = itertools.cycle(["down", "up"])
LOCK = threading.Lock()


def next_action() -> dict[str, Any]:
    with LOCK:
        direction = next(DIRECTIONS)
    return {"type": "scroll", "direction": direction, "reasoning": "fake model: keep the run going"}


def reply(request: dict[str, Any]) -> dict[str, Any]:
    """An Ollama chat response. Judge requests (a findings schema) get no findings."""
    schema = json.dumps(request.get("format") or {})
    content = {"findings": []} if '"findings"' in schema else next_action()
    return {
        "model": request.get("model", "fake"),
        "message": {"role": "assistant", "content": json.dumps(content)},
        "done": True,
        "prompt_eval_count": 0,
        "eval_count": 0,
    }


def make_handler(delay_s: float) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            if self.path != "/api/chat":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length") or 0)
            try:
                request = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                self.send_error(400)
                return
            time.sleep(delay_s)
            body = json.dumps(reply(request)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    return Handler


def serve(host: str, port: int, delay_s: float) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(delay_s))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("--delay", type=float, default=1.0, help="seconds per answer")
    args = parser.parse_args(argv)
    server = serve(args.host, args.port, args.delay)
    print(f"fake Ollama on {args.host}:{args.port}, {args.delay:g} s per answer", flush=True)
    server.serve_forever()


if __name__ == "__main__":  # pragma: no cover
    main()
