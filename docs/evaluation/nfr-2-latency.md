# NFR-2: API latency and live events during a run

**Requirement (SRS NFR-2):** with a run in progress, non-run API endpoints answer with a p95
below 300 ms, and live events reach the UI within 2 s.

**Result:** met with a wide margin. API p95 **10.5 ms**; slowest live event **14.0 ms**.

## Method

`scripts/measure_latency.py` runs against the composed stack (`docker compose up`):

1. It registers a user, creates a project for the demo shop and starts a run. The LLM is
   `scripts/fake_ollama.py`, a stand-in for Ollama that answers each request after 1 s, like a
   small local model. The run therefore keeps the worker, Chromium, PostgreSQL and Redis busy
   for the whole measurement, as a real run does.
2. Once the run is `running`, it opens the run's WebSocket and, for 20 s, sends GET requests to
   eight read endpoints from 4 threads in parallel, as fast as they are answered (far more than
   a dashboard sends).
3. It checks that the run was still running at the end, then cancels it.
4. Each live event's delay is the time from its `ts` (set when the worker stores it) to its
   arrival at the client. Events replayed on connect are not counted.

The same script runs in the CI compose job on every push and fails the build if NFR-2 is not met.

## Measurement (2026-12-07, MacBook, Docker via OrbStack)

4 threads for 20 s: 10027 requests (501.4 per second), all HTTP 200.

| Endpoint | Requests | p50 (ms) | p95 (ms) | max (ms) |
|---|---|---|---|---|
| `/api/auth/me` | 1253 | 6.0 | 8.0 | 43.1 |
| `/api/projects` | 1253 | 7.9 | 10.5 | 50.2 |
| `/api/projects/{projectId}` | 1254 | 7.4 | 10.1 | 58.9 |
| `/api/projects/{projectId}/runs` | 1255 | 8.5 | 11.1 | 59.5 |
| `/api/runs/{runId}` | 1254 | 7.3 | 9.9 | 35.0 |
| `/api/runs/{runId}/bugs` | 1252 | 8.3 | 10.9 | 60.1 |
| `/api/runs/{runId}/events` | 1253 | 8.0 | 10.4 | 32.6 |
| `/api/runs/{runId}/steps` | 1253 | 8.4 | 10.8 | 32.1 |
| **All** | **10027** | **7.8** | **10.5** | **60.1** |

| Live events | Count | p50 (ms) | p95 (ms) | max (ms) |
|---|---|---|---|---|
| Delay from stored to received | 16 | 6.6 | 14.0 | 14.0 |

The socket closed with code 1000 after the run was cancelled (final status: cancelled).

## Reproduce

```bash
python scripts/fake_ollama.py --port 11435 &          # 11434 if no real Ollama is running
OLLAMA_BASE_URL=http://host.docker.internal:11435 docker compose up -d --build
python scripts/measure_latency.py --seconds 20 --json latency.json
```
