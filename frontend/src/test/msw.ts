/** A mock API for tests (MSW): each test adds the handlers it needs with `server.use(...)`. */
import { QueryClient } from "@tanstack/react-query";
import { setupServer } from "msw/node";
import { afterAll, afterEach, beforeAll } from "vitest";

export const API = "http://api.test";
export const url = (path: string) => `${API}${path}`;

export const server = setupServer();

/** Call at the top of a test file: every request must have a handler. */
export function mockApiServer() {
  beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());
}

export function testQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  });
}

export const problem = (status: number, title: string, extra: Record<string, unknown> = {}) => ({
  type: "about:blank",
  title,
  status,
  ...extra,
});

export const USER = {
  id: "7d1c4b52-9b0e-4c55-a3a4-1d2f0b6c9e01",
  email: "ada@example.com",
  created_at: "2026-12-07T10:00:00Z",
};
