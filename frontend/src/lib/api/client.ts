/**
 * The typed API client (ADR 0018). Paths, parameters and bodies are typed from
 * docs/architecture/openapi.yaml (schema.d.ts is generated from it; a test checks it is current).
 *
 * Every request:
 * - carries the session cookies (`credentials: "include"`); the tokens are httpOnly and never
 *   touched here (ADR 0003);
 * - sends the `X-CSRF-Token` header on state-changing methods, copied from the readable
 *   `csrf_token` cookie;
 * - on a 401, refreshes the session once and repeats the request. Parallel requests share one
 *   refresh, because each refresh replaces the refresh token. If the refresh fails, the session
 *   is over: `onSessionLost` is called (the app then sends the user to the login page).
 *
 * Failures become an `ApiError` built from the problem+json body.
 */

import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

/**
 * The spec makes `X-CSRF-Token` a required header of every state-changing operation. This client
 * adds it to each request itself, so callers do not pass it: the type drops it from `header`.
 */
type WithoutCsrf<Op> = Op extends { parameters: { header: infer H } }
  ? Omit<Op, "parameters"> & {
      parameters: Omit<Op["parameters"], "header"> & { header?: Omit<H, typeof CSRF_HEADER> };
    }
  : Op;
export type ClientPaths = { [P in keyof paths]: { [M in keyof paths[P]]: WithoutCsrf<paths[P][M]> } };

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export const CSRF_COOKIE = "csrf_token";
export const CSRF_HEADER = "X-CSRF-Token";
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);
/** Answered with 401 for a reason that a refresh cannot fix (wrong password, no session). */
const NO_RETRY = ["/api/auth/login", "/api/auth/register", "/api/auth/refresh"];

/** An error response from the API (RFC 9457 problem details), or a network failure (status 0). */
export class ApiError extends Error {
  readonly status: number;
  readonly title: string;
  readonly detail?: string;
  /** Field name -> message, from a 422's `errors`. */
  readonly fieldErrors: Record<string, string>;
  /** Seconds to wait, from a 429 or 503 `Retry-After` header. */
  readonly retryAfter?: number;

  constructor(
    status: number,
    title: string,
    options: { detail?: string; fieldErrors?: Record<string, string>; retryAfter?: number } = {},
  ) {
    super(options.detail ?? title);
    this.name = "ApiError";
    this.status = status;
    this.title = title;
    this.detail = options.detail;
    this.fieldErrors = options.fieldErrors ?? {};
    this.retryAfter = options.retryAfter;
  }
}

export function readCookie(name: string, cookies: string): string | undefined {
  for (const part of cookies.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return decodeURIComponent(rest.join("="));
  }
  return undefined;
}

/** The ApiError for an error response, from its parsed body (a problem, or anything else). */
export function toApiError(response: Response, body: unknown): ApiError {
  const problem = (typeof body === "object" && body !== null ? body : {}) as Partial<
    Schemas["Problem"]
  >;
  // Pydantic prefixes custom messages with "Value error, "; the user needs only the message.
  const fieldErrors = Object.fromEntries(
    (problem.errors ?? []).map((e) => [e.field, e.message.replace(/^Value error, /, "")]),
  );
  const retryAfter = Number(response.headers.get("Retry-After"));
  return new ApiError(response.status, problem.title ?? (response.statusText || "Error"), {
    detail: problem.detail,
    fieldErrors,
    retryAfter: Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : undefined,
  });
}

export type ApiOptions = {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  /** Where the CSRF cookie is read from; the browser's cookies by default. */
  cookies?: () => string;
  onSessionLost?: () => void;
};

export function createApi(options: ApiOptions = {}) {
  const baseUrl = (options.baseUrl ?? API_URL).replace(/\/+$/, "");
  const fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
  const cookies = options.cookies ?? (() => (typeof document === "undefined" ? "" : document.cookie));
  let refreshing: Promise<boolean> | null = null;

  function withCsrf(request: Request): Request {
    if (!UNSAFE.has(request.method)) return request;
    const token = readCookie(CSRF_COOKIE, cookies());
    if (!token) return request;
    const headers = new Headers(request.headers);
    headers.set(CSRF_HEADER, token);
    return new Request(request, { headers });
  }

  /**
   * One refresh at a time; every request that got a 401 meanwhile waits for it. Without a CSRF
   * cookie there is no session to renew (the API gives both the same lifetime, and refreshing
   * needs the token), so nothing is sent.
   */
  function refresh(): Promise<boolean> {
    if (!readCookie(CSRF_COOKIE, cookies())) return Promise.resolve(false);
    refreshing ??= fetchImpl(
      withCsrf(new Request(`${baseUrl}/api/auth/refresh`, { method: "POST", credentials: "include" })),
    )
      .then((response) => response.ok)
      .catch(() => false)
      .finally(() => {
        refreshing = null;
      });
    return refreshing;
  }

  async function send(request: Request): Promise<Response> {
    const retry = request.clone(); // the body can be read only once
    let response = await fetchImpl(withCsrf(request));
    const path = new URL(request.url).pathname;
    if (response.status === 401 && !NO_RETRY.includes(path)) {
      if (await refresh()) {
        response = await fetchImpl(withCsrf(retry));
      }
      if (response.status === 401) options.onSessionLost?.();
    }
    return response;
  }

  const client = createClient<ClientPaths>({ baseUrl, fetch: send, credentials: "include" });
  return { client, baseUrl };
}

export type Api = ReturnType<typeof createApi>;

/**
 * The data of an openapi-fetch result, or the ApiError it stands for. Network failures (the
 * API cannot be reached) become an ApiError with status 0.
 */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result: { data?: T; error?: unknown; response: Response };
  try {
    result = await call;
  } catch {
    throw new ApiError(0, "Network error", {
      detail: "The Bug Hunter API cannot be reached. Check your connection and try again.",
    });
  }
  if (!result.response.ok) throw toApiError(result.response, result.error);
  return result.data as T;
}
