import { useQueryClient } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { API, problem, server, testQueryClient, url, USER, mockApiServer } from "@/test/msw";

import { ApiError } from "./api/client";
import { ApiProvider, ME_KEY, makeQueryClient, shouldRetry, useApi } from "./api/provider";
import { authErrorMessage, safeNext, useLogin, useLogout, useMe, useRegister } from "./auth";

mockApiServer();

function setup() {
  const queryClient = testQueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <ApiProvider queryClient={queryClient} options={{ baseUrl: API, cookies: () => "csrf_token=c" }}>
      {children}
    </ApiProvider>
  );
  return { queryClient, wrapper };
}

const unauthorized = () => HttpResponse.json(problem(401, "Unauthorized"), { status: 401 });

describe("useMe", () => {
  it("is the signed-in user", async () => {
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.json(USER)));
    const { result } = renderHook(() => useMe(), setup());
    await waitFor(() => expect(result.current.data).toEqual(USER));
  });

  it("is null when nobody is signed in", async () => {
    server.use(
      http.get(url("/api/auth/me"), unauthorized),
      http.post(url("/api/auth/refresh"), unauthorized),
    );
    const { result } = renderHook(() => useMe(), setup());
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toBeNull();
  });

  it("is an error when the API fails", async () => {
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.json(problem(503, "Unavailable"), { status: 503 })));
    const { result } = renderHook(() => useMe(), setup());
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error?.status).toBe(503);
  });
});

describe("signing in, up and out", () => {
  it.each([
    ["login", "/api/auth/login", useLogin],
    ["register", "/api/auth/register", useRegister],
  ] as const)("%s stores the user and drops the previous user's data", async (_, path, hook) => {
    server.use(http.post(url(path), () => HttpResponse.json(USER, { status: path.endsWith("register") ? 201 : 200 })));
    const { queryClient, wrapper } = setup();
    queryClient.setQueryData(["projects"], ["someone else's"]);
    const { result } = renderHook(() => hook(), { wrapper });

    result.current.mutate({ email: USER.email, password: "a-long-password" });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(queryClient.getQueryData(ME_KEY)).toEqual(USER);
    expect(queryClient.getQueryData(["projects"])).toBeUndefined();
  });

  it("logout forgets the user", async () => {
    server.use(http.post(url("/api/auth/logout"), () => new HttpResponse(null, { status: 204 })));
    const { queryClient, wrapper } = setup();
    queryClient.setQueryData(ME_KEY, USER);
    const { result } = renderHook(() => useLogout(), { wrapper });

    result.current.mutate();

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(queryClient.getQueryData(ME_KEY)).toBeNull();
  });

  it("logout of an already ended session succeeds", async () => {
    server.use(
      http.post(url("/api/auth/logout"), unauthorized),
      http.post(url("/api/auth/refresh"), unauthorized),
    );
    const { result } = renderHook(() => useLogout(), setup());
    result.current.mutate();
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
  });

  it("logout reports other failures", async () => {
    server.use(http.post(url("/api/auth/logout"), () => HttpResponse.json(problem(503, "Unavailable"), { status: 503 })));
    const { queryClient, wrapper } = setup();
    queryClient.setQueryData(ME_KEY, USER);
    const { result } = renderHook(() => useLogout(), { wrapper });
    result.current.mutate();
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(queryClient.getQueryData(ME_KEY)).toEqual(USER);
  });

  it("a session lost during any request signs the user out", async () => {
    server.use(
      http.get(url("/api/projects"), unauthorized),
      http.post(url("/api/auth/refresh"), unauthorized),
    );
    const { queryClient, wrapper } = setup();
    queryClient.setQueryData(ME_KEY, USER);
    const { result } = renderHook(() => useApi(), { wrapper });

    await result.current.client.GET("/api/projects");

    expect(queryClient.getQueryData(ME_KEY)).toBeNull();
  });
});

describe("useApi", () => {
  it("needs the provider", () => {
    expect(() => renderHook(() => useApi())).toThrow("inside <ApiProvider>");
  });
});

describe("the query client", () => {
  it("retries only network failures and 503s, twice at most", () => {
    expect(shouldRetry(0, new ApiError(0, "Network error"))).toBe(true);
    expect(shouldRetry(1, new ApiError(503, "Unavailable"))).toBe(true);
    expect(shouldRetry(2, new ApiError(503, "Unavailable"))).toBe(false);
    expect(shouldRetry(0, new ApiError(404, "Not found"))).toBe(false);
    expect(shouldRetry(0, new Error("bug"))).toBe(false);
    expect(makeQueryClient().getDefaultOptions().queries?.retry).toBe(shouldRetry);
  });

  it("is one per page in the browser, not one per provider", () => {
    const wrapper = ({ children }: { children: ReactNode }) => <ApiProvider>{children}</ApiProvider>;
    const first = renderHook(() => useQueryClient(), { wrapper }).result.current;
    const second = renderHook(() => useQueryClient(), { wrapper }).result.current;
    expect(first).toBe(second);
  });
});

describe("safeNext", () => {
  it.each([
    [null, "/projects"],
    ["", "/projects"],
    ["/projects/p1", "/projects/p1"],
    ["/runs/r1?tab=bugs", "/runs/r1?tab=bugs"],
    ["//evil.example", "/projects"],
    ["/\\evil.example", "/projects"],
    ["https://evil.example", "/projects"],
    ["javascript:alert(1)", "/projects"],
  ])("%j -> %s", (next, expected) => {
    expect(safeNext(next)).toBe(expected);
  });
});

describe("authErrorMessage", () => {
  it.each([
    [new ApiError(401, "Unauthorized"), "login", "Invalid email or password."],
    [new ApiError(409, "Conflict"), "register", "This email is already registered. Sign in instead."],
    [new ApiError(422, "Invalid"), "login", "Invalid email or password."],
    [new ApiError(422, "Invalid", { fieldErrors: { email: "value is not a valid email address" } }), "register", "value is not a valid email address"],
    [new ApiError(422, "Invalid"), "register", "Please check the form and try again."],
    [new ApiError(429, "Too many", { retryAfter: 37 }), "login", "Too many attempts. Try again in 37 seconds."],
    [new ApiError(429, "Too many"), "login", "Too many attempts. Try again in a minute."],
    [new ApiError(0, "Network error", { detail: "Cannot reach it." }), "login", "Cannot reach it."],
    [new ApiError(0, "Network error"), "login", "The Bug Hunter API cannot be reached."],
    [new ApiError(503, "Unavailable"), "login", "The service is temporarily unavailable. Try again in a few seconds."],
    [new ApiError(500, "Internal"), "register", "Something went wrong. Please try again."],
  ] as const)("%o (%s)", (error, mode, message) => {
    expect(authErrorMessage(error, mode)).toBe(message);
  });
});
