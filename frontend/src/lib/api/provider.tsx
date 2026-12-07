"use client";

/**
 * Provides the API client and TanStack Query to the app (ADR 0018). Server data lives in the
 * query cache; components read it with hooks such as `useMe`.
 */

import { QueryClient, QueryClientProvider, isServer } from "@tanstack/react-query";
import { createContext, useContext, useState, type ReactNode } from "react";

import { ApiError, createApi, type Api, type ApiOptions } from "./client";

/** The query key of the signed-in user (`null` when nobody is signed in). */
export const ME_KEY = ["me"] as const;

/** Repeat only what may succeed on its own: a network failure or a 503. */
export function shouldRetry(failures: number, error: unknown): boolean {
  if (failures >= 2) return false;
  return error instanceof ApiError && (error.status === 0 || error.status === 503);
}

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { staleTime: 30_000, retry: shouldRetry, refetchOnWindowFocus: false },
      mutations: { retry: false },
    },
  });
}

let browserQueryClient: QueryClient | undefined;

/** A new client per server render; one for the whole page in the browser. */
function getQueryClient(): QueryClient {
  if (isServer) return makeQueryClient();
  browserQueryClient ??= makeQueryClient();
  return browserQueryClient;
}

const ApiContext = createContext<Api | null>(null);

export function useApi(): Api {
  const api = useContext(ApiContext);
  if (!api) throw new Error("useApi must be used inside <ApiProvider>");
  return api;
}

export function ApiProvider({
  children,
  queryClient,
  options,
}: {
  children: ReactNode;
  /** For tests: a fresh client per test. */
  queryClient?: QueryClient;
  options?: Omit<ApiOptions, "onSessionLost">;
}) {
  const [client] = useState(() => queryClient ?? getQueryClient());
  const [api] = useState(() =>
    createApi({
      ...options,
      // The session ended (expired, or logged out elsewhere): the guard sends the user to /login.
      onSessionLost: () => client.setQueryData(ME_KEY, null),
    }),
  );
  return (
    <QueryClientProvider client={client}>
      <ApiContext.Provider value={api}>{children}</ApiContext.Provider>
    </QueryClientProvider>
  );
}
