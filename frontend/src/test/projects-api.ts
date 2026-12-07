/**
 * An in-memory projects and runs API for component tests (MSW handlers), with the API's rules:
 * newest first, paging, a new URL clears consent, a new site also removes the saved login, the
 * password is never returned, a run needs consent (409), only an active run can be cancelled
 * (409). Tests read `db` / `runs` to check what was stored.
 */
import { http, HttpResponse } from "msw";

import type { Schemas } from "@/lib/api/client";

import { problem, url } from "./msw";

type Stored = Schemas["Project"] & { password?: string };

export function fakeProjectsApi() {
  const db = new Map<string, Stored>();
  let clock = Date.parse("2026-12-07T10:00:00Z");
  const now = () => new Date((clock += 60_000)).toISOString();
  const calls: { method: string; path: string; body?: unknown }[] = [];
  const runs = new Map<string, Schemas["Run"]>();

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

  const handlers = [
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

  return { db, add, runs, addRun, calls, handlers };
}
