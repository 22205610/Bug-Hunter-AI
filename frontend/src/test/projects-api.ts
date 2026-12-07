/**
 * An in-memory projects and runs API for component tests (MSW handlers), with the API's rules:
 * newest first, paging, a new URL clears consent, a new site also removes the saved login, the
 * password is never returned, a run needs consent (409), only an active run can be cancelled
 * (409). Tests read `db` / `runs` to check what was stored.
 *
 * Live events: `emit()` stores an event with the next seq and pushes it to the run's open
 * sockets (`publish: false` stores it only, like a missed publish). The socket replays stored
 * events after `?after_seq=`, closes with 1000 after `run.finished`, 4404 for an unknown run and
 * 4401 while `liveAuth` is false; `dropSockets()` breaks every open connection (1012).
 */
import { http, HttpResponse, ws } from "msw";

import type { Schemas } from "@/lib/api/client";
import type { RunEvent } from "@/lib/live-events";

import { problem, url } from "./msw";

type Stored = Schemas["Project"] & { password?: string };

export function fakeProjectsApi() {
  const db = new Map<string, Stored>();
  let clock = Date.parse("2026-12-07T10:00:00Z");
  const now = () => new Date((clock += 60_000)).toISOString();
  const calls: { method: string; path: string; body?: unknown }[] = [];
  const runs = new Map<string, Schemas["Run"]>();
  const events = new Map<string, RunEvent[]>();
  type Client = { send: (data: string) => void; close: (code?: number) => void };
  const sockets = new Map<string, Set<Client>>();
  const live = { auth: true, connections: [] as { runId: string; afterSeq: number }[] };

  /** MSW closes at once and drops messages not yet delivered; a real server sends them first. */
  function closeLater(client: Client, code: number) {
    setTimeout(() => client.close(code), 0);
  }

  function emit(runId: string, type: RunEvent["type"], data: object, { publish = true } = {}): RunEvent {
    const log = events.get(runId) ?? [];
    const event = { run_id: runId, seq: log.length + 1, ts: new Date().toISOString(), type, data } as RunEvent;
    events.set(runId, [...log, event]);
    if (publish) {
      for (const client of sockets.get(runId) ?? []) {
        client.send(JSON.stringify(event));
        if (type === "run.finished") closeLater(client, 1000);
      }
    }
    return event;
  }

  function dropSockets() {
    for (const clients of sockets.values()) for (const client of [...clients]) client.close(1012);
    sockets.clear();
  }

  /** What the API returns: everything but the password. */
  function out(stored: Stored): Schemas["Project"] {
    const project = { ...stored };
    delete project.password;
    return project;
  }
  const notFound = () => HttpResponse.json(problem(404, "Not Found"), { status: 404 });
  const origin = (u: string) => new URL(u).origin;

  function add(fields: Partial<Stored> & { name: string; base_url: string }): Stored {
    const at = now();
    const project: Stored = {
      id: crypto.randomUUID(),
      description: null,
      has_consent: false,
      consent_confirmed_at: null,
      has_credentials: false,
      credentials_username: null,
      created_at: at,
      updated_at: at,
      ...fields,
    };
    db.set(project.id, project);
    return project;
  }

  const DEFAULT_CONFIG: Schemas["RunConfig"] = {
    max_steps: 30,
    max_duration_s: 300,
    llm_provider: "gemini",
    detectors: ["console", "network", "performance", "visual", "validation"],
  };

  function addRun(projectId: string, fields: Partial<Schemas["Run"]> = {}): Schemas["Run"] {
    const run: Schemas["Run"] = {
      id: crypto.randomUUID(),
      project_id: projectId,
      status: "queued",
      config: DEFAULT_CONFIG,
      created_at: now(),
      started_at: null,
      finished_at: null,
      error: null,
      stats: { steps: 0, bugs: 0, llm_calls: 0, llm_fallbacks: 0, invalid_llm_outputs: 0 },
      ...fields,
    };
    runs.set(run.id, run);
    return run;
  }

  function record(method: string, path: string, body?: unknown) {
    calls.push({ method, path, body });
  }

  const runNotFound = () => HttpResponse.json(problem(404, "Not Found", { detail: "Run not found." }), { status: 404 });

  const liveLink = ws.link("ws://api.test/api/ws/runs/:id");

  const handlers = [
    liveLink.addEventListener("connection", ({ client, params }) => {
      const runId = String(params.id);
      const afterSeq = Number(new URL(String(client.url)).searchParams.get("after_seq") ?? 0);
      live.connections.push({ runId, afterSeq });
      if (!live.auth) return client.close(4401, "not logged in");
      if (!runs.has(runId)) return client.close(4404, "run not found");
      const replay = (events.get(runId) ?? []).filter((e) => e.seq > afterSeq);
      for (const event of replay) client.send(JSON.stringify(event));
      if ((events.get(runId) ?? []).some((e) => e.type === "run.finished")) return closeLater(client, 1000);
      const set = sockets.get(runId) ?? new Set<Client>();
      set.add(client);
      sockets.set(runId, set);
      client.addEventListener("close", () => set.delete(client));
    }),
    http.get(url("/api/runs/:id/events"), ({ params, request }) => {
      if (!runs.has(String(params.id))) return runNotFound();
      const afterSeq = Number(new URL(request.url).searchParams.get("after_seq") ?? 0);
      return HttpResponse.json((events.get(String(params.id)) ?? []).filter((e) => e.seq > afterSeq));
    }),
    http.get(url("/api/projects/:id/runs"), ({ params, request }) => {
      if (!db.has(String(params.id))) return notFound();
      const q = new URL(request.url).searchParams;
      const limit = Number(q.get("limit") ?? 20);
      const offset = Number(q.get("offset") ?? 0);
      const all = [...runs.values()]
        .filter((r) => r.project_id === params.id)
        .sort((a, b) => b.created_at.localeCompare(a.created_at));
      return HttpResponse.json({ total: all.length, limit, offset, items: all.slice(offset, offset + limit) });
    }),
    http.post(url("/api/projects/:id/runs"), async ({ params, request }) => {
      const project = db.get(String(params.id));
      if (!project) return notFound();
      const body = (await request.json()) as Schemas["RunConfig"];
      record("POST", `/api/projects/${project.id}/runs`, body);
      if (!project.has_consent) {
        return HttpResponse.json(
          problem(409, "Conflict", {
            detail: "Confirm that you own this site or have permission to test it before starting a run.",
          }),
          { status: 409 },
        );
      }
      return HttpResponse.json(addRun(project.id, { config: { ...DEFAULT_CONFIG, ...body } }), { status: 202 });
    }),
    http.get(url("/api/runs/:id"), ({ params }) => {
      const run = runs.get(String(params.id));
      return run ? HttpResponse.json(run) : runNotFound();
    }),
    http.post(url("/api/runs/:id/cancel"), ({ params }) => {
      const run = runs.get(String(params.id));
      if (!run) return runNotFound();
      record("POST", `/api/runs/${run.id}/cancel`);
      if (run.status !== "queued" && run.status !== "running") {
        return HttpResponse.json(problem(409, "Conflict", { detail: "The run has already finished." }), {
          status: 409,
        });
      }
      Object.assign(run, { status: "cancelled", finished_at: now() });
      return HttpResponse.json(run, { status: 202 });
    }),
    http.get(url("/api/projects"), ({ request }) => {
      const q = new URL(request.url).searchParams;
      const limit = Number(q.get("limit") ?? 20);
      const offset = Number(q.get("offset") ?? 0);
      const all = [...db.values()].sort((a, b) => b.created_at.localeCompare(a.created_at));
      return HttpResponse.json({
        total: all.length,
        limit,
        offset,
        items: all.slice(offset, offset + limit).map(out),
      });
    }),
    http.post(url("/api/projects"), async ({ request }) => {
      const body = (await request.json()) as Schemas["ProjectCreate"];
      record("POST", "/api/projects", body);
      return HttpResponse.json(out(add({ ...body, description: body.description ?? null })), {
        status: 201,
      });
    }),
    http.get(url("/api/projects/:id"), ({ params }) => {
      const project = db.get(String(params.id));
      return project ? HttpResponse.json(out(project)) : notFound();
    }),
    http.patch(url("/api/projects/:id"), async ({ params, request }) => {
      const project = db.get(String(params.id));
      if (!project) return notFound();
      const body = (await request.json()) as Schemas["ProjectUpdate"];
      record("PATCH", `/api/projects/${project.id}`, body);
      if (body.name !== undefined) project.name = body.name;
      if (body.description !== undefined) project.description = body.description || null;
      if (body.base_url !== undefined && body.base_url !== project.base_url) {
        if (origin(body.base_url) !== origin(project.base_url)) {
          Object.assign(project, { has_credentials: false, credentials_username: null, password: undefined });
        }
        Object.assign(project, { base_url: body.base_url, has_consent: false, consent_confirmed_at: null });
      }
      project.updated_at = now();
      return HttpResponse.json(out(project));
    }),
    http.delete(url("/api/projects/:id"), ({ params }) => {
      record("DELETE", `/api/projects/${String(params.id)}`);
      return db.delete(String(params.id)) ? new HttpResponse(null, { status: 204 }) : notFound();
    }),
    http.post(url("/api/projects/:id/consent"), async ({ params, request }) => {
      const project = db.get(String(params.id));
      if (!project) return notFound();
      record("POST", `/api/projects/${project.id}/consent`, await request.json());
      Object.assign(project, { has_consent: true, consent_confirmed_at: now(), updated_at: now() });
      return HttpResponse.json(out(project));
    }),
    http.put(url("/api/projects/:id/credentials"), async ({ params, request }) => {
      const project = db.get(String(params.id));
      if (!project) return notFound();
      const body = (await request.json()) as Schemas["TargetCredentials"];
      record("PUT", `/api/projects/${project.id}/credentials`, body);
      Object.assign(project, {
        has_credentials: true,
        credentials_username: body.username,
        password: body.password,
        updated_at: now(),
      });
      return new HttpResponse(null, { status: 204 });
    }),
    http.delete(url("/api/projects/:id/credentials"), ({ params }) => {
      const project = db.get(String(params.id));
      if (!project) return notFound();
      record("DELETE", `/api/projects/${project.id}/credentials`);
      Object.assign(project, {
        has_credentials: false,
        credentials_username: null,
        password: undefined,
        updated_at: now(),
      });
      return new HttpResponse(null, { status: 204 });
    }),
  ];

  return { db, add, runs, addRun, calls, handlers, events, emit, live, dropSockets };
}
