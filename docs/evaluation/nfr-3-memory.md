# NFR-3: memory use with a run in progress

**Requirement (SRS NFR-3):** the full stack plus one run uses at most 4 GB of RAM, Ollama
excluded, measured with `docker stats`.

**Result:** met with a wide margin. Peak **549 MiB** for all containers together (about 14% of
the limit); 525 MiB on average during the run, 350 MiB idle.

## Method (2026-12-07, commit `a03348d`)

- **Machine:** the development MacBook (8 GB RAM), OrbStack with Docker Engine 29.8.2. The
  numbers are the containers' own memory (`docker stats`), not the virtual machine around
  them.
- **Stack:** `docker compose up` (frontend, backend, worker, PostgreSQL, Redis, demo shop).
- **Run:** one 30-step run on the demo shop (all bugs on), started through the API. The LLM
  was `scripts/fake_ollama.py`, a stand-in that answers every request after 1 s. Ollama is
  excluded by the requirement, and the stand-in keeps the measurement free of a model's own
  memory while the worker, Chromium, the database and the shop do their real work. The run
  completed its 30 steps in 59 s.
- **Sampling:** `docker stats --no-stream` before the run and then every 3–5 s until the run
  ended (12 samples). The test account and its run were deleted afterwards.

To repeat it: start `scripts/fake_ollama.py --host 0.0.0.0 --port 11435 --delay 1.0`, start the
worker with `OLLAMA_BASE_URL=http://host.docker.internal:11435 docker compose up -d --no-deps
worker`, start a 30-step Ollama run, and sample `docker stats` until it ends. Afterwards run
`docker compose up -d --no-deps worker` to point the worker at Ollama again.

## Peak per container

| Container | Peak (MiB) |
| --- | ---: |
| worker (agent + Chromium) | 254 |
| backend | 112 |
| frontend | 83 |
| PostgreSQL | 68 |
| demo shop | 43 |
| Redis | 9 |
| **Total (peak of the sum)** | **549** |

The worker with its browser is about half of the total. A run with a real model adds that
model's memory outside the stack (`gemma3:4b` alone is a 3.3 GB download, and Ollama's
prompt cache can grow further, see the README), which is why the requirement excludes it.
