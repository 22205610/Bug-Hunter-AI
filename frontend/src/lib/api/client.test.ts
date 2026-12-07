import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";

import { problem, server, url, USER, mockApiServer } from "@/test/msw";

import { ApiError, createApi, readCookie, toApiError, unwrap } from "./client";

mockApiServer();

function api(onSessionLost = vi.fn(), cookies = "theme=dark; csrf_token=tok%3D1") {
  return createApi({ baseUrl: "http://api.test/", cookies: () => cookies, onSessionLost });
}

describe("readCookie", () => {
  it("finds and decodes a cookie among others", () => {
    expect(readCookie("csrf_token", "a=1; csrf_token=x%3Dy=z; b=2")).toBe("x=y=z");
    expect(readCookie("csrf_token", "a=1")).toBeUndefined();
    expect(readCookie("csrf_token", "")).toBeUndefined();
  });
});

describe("requests", () => {
  it("send cookies, and the CSRF header only on state-changing methods", async () => {
    // Recorded where the request leaves the client: MSW's Node interceptor drops `credentials`.
    const seen: { method: string; csrf: string | null; credentials: string }[] = [];
    const fetchImpl = (request: Request) => {
      seen.push({
        method: request.method,
        csrf: request.headers.get("X-CSRF-Token"),
        credentials: request.credentials,
      });
      return fetch(request);
    };
    server.use(
      http.get(url("/api/auth/me"), () => HttpResponse.json(USER)),
      http.post(url("/api/auth/logout"), () => new HttpResponse(null, { status: 204 })),
    );
    const { client } = createApi({
      baseUrl: "http://api.test",
      cookies: () => "theme=dark; csrf_token=tok%3D1",
      fetchImpl: fetchImpl as typeof fetch,
    });

    await unwrap(client.GET("/api/auth/me"));
    await unwrap(client.POST("/api/auth/logout"));

    expect(seen).toEqual([
      { method: "GET", csrf: null, credentials: "include" },
      { method: "POST", csrf: "tok=1", credentials: "include" },
    ]);
  });

  it("send no CSRF header when there is no CSRF cookie", async () => {
    let csrf: string | null = "unset";
    server.use(
      http.post(url("/api/auth/login"), ({ request }) => {
        csrf = request.headers.get("X-CSRF-Token");
        return HttpResponse.json(USER);
      }),
    );
    await unwrap(api(vi.fn(), "").client.POST("/api/auth/login", { body: { email: "a@b.co", password: "p" } }));
    expect(csrf).toBeNull();
  });

  it("strip trailing slashes from the base URL", () => {
    expect(api().baseUrl).toBe("http://api.test");
  });

  it("type the CSRF header as optional but keep path parameters required", () => {
    const { client } = api();
    // Compile-time checks only; these requests are never awaited or sent.
    const typed = () => {
      void client.POST("/api/projects", { body: { name: "n", base_url: "https://x.example" } });
      // @ts-expect-error the project id is required
      void client.GET("/api/projects/{projectId}", {});
    };
    expect(typed).toBeTypeOf("function");
  });
});

describe("errors", () => {
  it("become an ApiError with the problem's title, detail and field errors", async () => {
    server.use(
      http.post(url("/api/auth/register"), () =>
        HttpResponse.json(
          problem(422, "Validation failed", {
            detail: "1 field is invalid",
            errors: [{ field: "password", message: "String should have at least 10 characters" }],
          }),
          { status: 422, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    const error = await unwrap(
      api().client.POST("/api/auth/register", { body: { email: "a@b.co", password: "short" } }),
    ).catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 422,
      title: "Validation failed",
      detail: "1 field is invalid",
      message: "1 field is invalid",
      fieldErrors: { password: "String should have at least 10 characters" },
      retryAfter: undefined,
    });
  });

  it("carry Retry-After from a 429", async () => {
    server.use(
      http.post(url("/api/auth/login"), () =>
        HttpResponse.json(problem(429, "Too many requests"), {
          status: 429,
          headers: { "Retry-After": "42" },
        }),
      ),
    );
    const error = await unwrap(
      api().client.POST("/api/auth/login", { body: { email: "a@b.co", password: "p" } }),
    ).catch((e: unknown) => e);
    expect(error).toMatchObject({ status: 429, retryAfter: 42, message: "Too many requests" });
  });

  it("fall back to the status text when the body is not a problem", () => {
    const response = new Response("oops", { status: 502, statusText: "Bad Gateway" });
    expect(toApiError(response, "oops")).toMatchObject({ status: 502, title: "Bad Gateway" });
    expect(toApiError(new Response(null, { status: 500 }), null).title).toBe("Error");
    expect(toApiError(new Response(null, { status: 503, headers: { "Retry-After": "soon" } }), {}).retryAfter).toBeUndefined();
  });

  it("are status 0 when the API cannot be reached", async () => {
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.error()));
    const error = await unwrap(api().client.GET("/api/auth/me")).catch((e: unknown) => e);
    expect(error).toMatchObject({ status: 0, title: "Network error" });
    expect((error as ApiError).detail).toMatch(/cannot be reached/);
  });
});

describe("an expired session", () => {
  it("is refreshed once and the request repeated, body included", async () => {
    let refreshed = 0;
    const bodies: unknown[] = [];
    server.use(
      http.post(url("/api/auth/refresh"), ({ request }) => {
        refreshed += 1;
        expect(request.headers.get("X-CSRF-Token")).toBe("tok=1");
        return new HttpResponse(null, { status: 204 });
      }),
      http.post(url("/api/projects"), async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? HttpResponse.json(problem(401, "Unauthorized"), { status: 401 })
          : HttpResponse.json({ id: "p1" }, { status: 201 });
      }),
    );
    const onSessionLost = vi.fn();
    const body = { name: "Shop", base_url: "https://shop.example" };

    const project = await unwrap(api(onSessionLost).client.POST("/api/projects", { body }));

    expect(project).toEqual({ id: "p1" });
    expect(refreshed).toBe(1);
    expect(bodies).toEqual([body, body]);
    expect(onSessionLost).not.toHaveBeenCalled();
  });

  it("is refreshed only once for requests that fail together", async () => {
    let refreshed = 0;
    let valid = false;
    server.use(
      http.post(url("/api/auth/refresh"), async () => {
        refreshed += 1;
        await new Promise((r) => setTimeout(r, 20));
        valid = true;
        return new HttpResponse(null, { status: 204 });
      }),
      http.get(url("/api/auth/me"), () =>
        valid ? HttpResponse.json(USER) : HttpResponse.json(problem(401, "Unauthorized"), { status: 401 }),
      ),
    );
    const { client } = api();

    const users = await Promise.all([1, 2, 3].map(() => unwrap(client.GET("/api/auth/me"))));

    expect(users).toEqual([USER, USER, USER]);
    expect(refreshed).toBe(1);
  });

  it("is lost when the refresh fails: the caller gets the 401", async () => {
    server.use(
      http.post(url("/api/auth/refresh"), () =>
        HttpResponse.json(problem(401, "Unauthorized"), { status: 401 }),
      ),
      http.get(url("/api/auth/me"), () =>
        HttpResponse.json(problem(401, "Unauthorized"), { status: 401 }),
      ),
    );
    const onSessionLost = vi.fn();

    const error = await unwrap(api(onSessionLost).client.GET("/api/auth/me")).catch((e: unknown) => e);

    expect(error).toMatchObject({ status: 401 });
    expect(onSessionLost).toHaveBeenCalledOnce();
  });

  it("is lost when the refresh cannot be sent at all", async () => {
    server.use(
      http.post(url("/api/auth/refresh"), () => HttpResponse.error()),
      http.get(url("/api/auth/me"), () =>
        HttpResponse.json(problem(401, "Unauthorized"), { status: 401 }),
      ),
    );
    const onSessionLost = vi.fn();
    await unwrap(api(onSessionLost).client.GET("/api/auth/me")).catch(() => undefined);
    expect(onSessionLost).toHaveBeenCalledOnce();
  });

  it("is not refreshed without a CSRF cookie: there is no session to renew", async () => {
    let refreshes = 0;
    server.use(
      http.get(url("/api/auth/me"), () =>
        HttpResponse.json(problem(401, "Unauthorized"), { status: 401 }),
      ),
      http.post(url("/api/auth/refresh"), () => {
        refreshes += 1;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const onSessionLost = vi.fn();
    const error = await unwrap(api(onSessionLost, "theme=dark").client.GET("/api/auth/me")).catch(
      (e: unknown) => e,
    );
    expect(error).toMatchObject({ status: 401 });
    expect(onSessionLost).toHaveBeenCalledOnce();
    expect(refreshes).toBe(0);
  });

  it.each(["/api/auth/login", "/api/auth/register"] as const)(
    "is not what a 401 from %s means: no refresh",
    async (path) => {
      let refreshes = 0;
      server.use(
        http.post(url(path), () => HttpResponse.json(problem(401, "Unauthorized"), { status: 401 })),
        http.post(url("/api/auth/refresh"), () => {
          refreshes += 1;
          return new HttpResponse(null, { status: 204 });
        }),
      );
      const onSessionLost = vi.fn();
      const error = await unwrap(
        api(onSessionLost).client.POST(path, { body: { email: "a@b.co", password: "p" } }),
      ).catch((e: unknown) => e);
      expect(error).toMatchObject({ status: 401 });
      expect(onSessionLost).not.toHaveBeenCalled();
      expect(refreshes).toBe(0);
    },
  );
});
