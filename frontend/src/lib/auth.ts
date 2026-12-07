"use client";

/** The session: who is signed in, and signing in, up and out (US-1, US-2). */

import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, unwrap, type Schemas } from "./api/client";
import { ME_KEY, useApi } from "./api/provider";

export type User = Schemas["User"];
export type Credentials = Schemas["Credentials"];

export const PASSWORD_MIN = 10;
export const PASSWORD_MAX = 128;

/** The signed-in user, or `null` when nobody is (a 401 is an answer here, not an error). */
export function useMe() {
  const { client } = useApi();
  return useQuery<User | null, ApiError>({
    queryKey: ME_KEY,
    queryFn: async () => {
      try {
        return await unwrap(client.GET("/api/auth/me"));
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null;
        throw error;
      }
    },
  });
}

/**
 * Drops every cached answer except who is signed in, then sets that. (`clear()` would also drop
 * the `me` query that mounted components observe, and they would never see the new value.)
 */
function switchUser(queryClient: QueryClient, user: User | null) {
  queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== ME_KEY[0] });
  queryClient.setQueryData(ME_KEY, user);
}

function useSignIn(path: "/api/auth/login" | "/api/auth/register") {
  const { client } = useApi();
  const queryClient = useQueryClient();
  return useMutation<User, ApiError, Credentials>({
    mutationFn: (body) => unwrap(client.POST(path, { body })),
    onSuccess: (user) => switchUser(queryClient, user), // nothing of a previous user survives
  });
}

export function useLogin() {
  return useSignIn("/api/auth/login");
}

export function useRegister() {
  return useSignIn("/api/auth/register");
}

export function useLogout() {
  const { client } = useApi();
  const queryClient = useQueryClient();
  return useMutation<void, ApiError, void>({
    mutationFn: async () => {
      try {
        await unwrap(client.POST("/api/auth/logout"));
      } catch (error) {
        // Already signed out (401) is the outcome we wanted; anything else is a real failure.
        if (!(error instanceof ApiError && error.status === 401)) throw error;
      }
    },
    onSuccess: () => switchUser(queryClient, null),
  });
}

/**
 * Where to go after signing in: the `next` parameter if it is a path of this app, otherwise the
 * projects page. Never another origin (`//evil.example`, `https://…`): an open redirect.
 */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) {
    return "/projects";
  }
  return next;
}

/** A plain-language message for a failed sign-in or registration. */
export function authErrorMessage(error: ApiError, mode: "login" | "register"): string {
  switch (error.status) {
    case 401:
      return "Invalid email or password.";
    case 409:
      return "This email is already registered. Sign in instead.";
    case 422:
      return mode === "login"
        ? "Invalid email or password."
        : (Object.values(error.fieldErrors)[0] ?? "Please check the form and try again.");
    case 429:
      return error.retryAfter
        ? `Too many attempts. Try again in ${error.retryAfter} seconds.`
        : "Too many attempts. Try again in a minute.";
    case 0:
      return error.detail ?? "The Bug Hunter API cannot be reached.";
    case 503:
      return "The service is temporarily unavailable. Try again in a few seconds.";
    default:
      return "Something went wrong. Please try again.";
  }
}
