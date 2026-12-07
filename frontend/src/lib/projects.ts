"use client";

/** Projects: list, create, edit, delete, testing consent and the saved site login (US-3..6). */

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, unwrap, type Schemas } from "./api/client";
import { useApi } from "./api/provider";

export type Project = Schemas["Project"];
export type ProjectCreate = Schemas["ProjectCreate"];
export type ProjectUpdate = Schemas["ProjectUpdate"];
export type SiteLogin = Schemas["TargetCredentials"];

export const PAGE_SIZE = 20;
export const NAME_MAX = 100;
export const URL_MAX = 2048;
export const DESCRIPTION_MAX = 1000;
export const LOGIN_MAX = 200;

export const projectKeys = {
  all: ["projects"] as const,
  page: (offset: number) => ["projects", "page", offset] as const,
  one: (id: string) => ["projects", "one", id] as const,
};

/** One page of the user's projects, newest first; the previous page stays shown while paging. */
export function useProjects(offset: number) {
  const { client } = useApi();
  return useQuery<Schemas["ProjectPage"], ApiError>({
    queryKey: projectKeys.page(offset),
    queryFn: () =>
      unwrap(client.GET("/api/projects", { params: { query: { limit: PAGE_SIZE, offset } } })),
    placeholderData: keepPreviousData,
  });
}

export function useProject(id: string) {
  const { client } = useApi();
  return useQuery<Project, ApiError>({
    queryKey: projectKeys.one(id),
    queryFn: () =>
      unwrap(client.GET("/api/projects/{projectId}", { params: { path: { projectId: id } } })),
    enabled: id !== "", // e.g. a run page before the run (and so its project id) has loaded
  });
}

/** After a change: the project's new state, and every list page is stale. */
function useStore() {
  const queryClient = useQueryClient();
  return {
    project(project: Project) {
      queryClient.setQueryData(projectKeys.one(project.id), project);
      return queryClient.invalidateQueries({ queryKey: ["projects", "page"] });
    },
    async reload(id: string) {
      await queryClient.invalidateQueries({ queryKey: projectKeys.one(id) });
      await queryClient.invalidateQueries({ queryKey: ["projects", "page"] });
    },
    forget(id: string) {
      queryClient.removeQueries({ queryKey: projectKeys.one(id) });
      return queryClient.invalidateQueries({ queryKey: ["projects", "page"] });
    },
  };
}

export function useCreateProject() {
  const { client } = useApi();
  const store = useStore();
  return useMutation<Project, ApiError, ProjectCreate>({
    mutationFn: (body) => unwrap(client.POST("/api/projects", { body })),
    onSuccess: (project) => store.project(project),
  });
}

export function useUpdateProject(id: string) {
  const { client } = useApi();
  const store = useStore();
  return useMutation<Project, ApiError, ProjectUpdate>({
    mutationFn: (body) =>
      unwrap(client.PATCH("/api/projects/{projectId}", { params: { path: { projectId: id } }, body })),
    onSuccess: (project) => store.project(project),
  });
}

export function useDeleteProject(id: string) {
  const { client } = useApi();
  const store = useStore();
  return useMutation<void, ApiError, void>({
    mutationFn: async () => {
      await unwrap(client.DELETE("/api/projects/{projectId}", { params: { path: { projectId: id } } }));
    },
    onSuccess: () => store.forget(id),
  });
}

/** Records that the user owns the site or may test it (FR-6): the user and the time. */
export function useConfirmConsent(id: string) {
  const { client } = useApi();
  const store = useStore();
  return useMutation<Project, ApiError, void>({
    mutationFn: () =>
      unwrap(
        client.POST("/api/projects/{projectId}/consent", {
          params: { path: { projectId: id } },
          body: { confirmed: true },
        }),
      ),
    onSuccess: (project) => store.project(project),
  });
}

/** Stores the site login, encrypted by the API; the password is never sent back (FR-5). */
export function useSaveLogin(id: string) {
  const { client } = useApi();
  const store = useStore();
  return useMutation<void, ApiError, SiteLogin>({
    mutationFn: async (body) => {
      await unwrap(
        client.PUT("/api/projects/{projectId}/credentials", { params: { path: { projectId: id } }, body }),
      );
    },
    onSuccess: () => store.reload(id),
  });
}

export function useRemoveLogin(id: string) {
  const { client } = useApi();
  const store = useStore();
  return useMutation<void, ApiError, void>({
    mutationFn: async () => {
      await unwrap(
        client.DELETE("/api/projects/{projectId}/credentials", { params: { path: { projectId: id } } }),
      );
    },
    onSuccess: () => store.reload(id),
  });
}

// --- checks before sending (the API checks again) ---------------------------------------------

export const URL_MESSAGE = "Enter an http(s) URL, like https://shop.example.com."; // US-4

/** The same rule as the API: absolute http(s), a host, no embedded login, no spaces. */
export function urlError(value: string): string | undefined {
  const url = value.trim();
  if (!url) return "Enter the site's URL.";
  if (url.length > URL_MAX) return `Use at most ${URL_MAX} characters.`;
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return URL_MESSAGE;
  }
  if (!["http:", "https:"].includes(parsed.protocol) || !parsed.hostname || /\s/.test(url)) {
    return URL_MESSAGE;
  }
  if (parsed.username || parsed.password) {
    return "Remove the login from the URL; save it under Site login instead.";
  }
  return undefined;
}

export type ProjectErrors = { name?: string; base_url?: string; description?: string };

export function projectErrors(values: { name: string; base_url: string; description: string }) {
  const errors: ProjectErrors = {};
  const name = values.name.trim();
  if (!name) errors.name = "Enter a name.";
  else if (name.length > NAME_MAX) errors.name = `Use at most ${NAME_MAX} characters.`;
  const url = urlError(values.base_url);
  if (url) errors.base_url = url;
  if (values.description.trim().length > DESCRIPTION_MAX) {
    errors.description = `Use at most ${DESCRIPTION_MAX} characters.`;
  }
  return errors;
}

export type LoginErrors = { username?: string; password?: string };

export function loginErrors(values: SiteLogin): LoginErrors {
  const errors: LoginErrors = {};
  if (!values.username.trim()) errors.username = "Enter the username or email for the site.";
  else if (values.username.length > LOGIN_MAX) errors.username = `Use at most ${LOGIN_MAX} characters.`;
  if (!values.password) errors.password = "Enter the password for the site.";
  else if (values.password.length > LOGIN_MAX) errors.password = `Use at most ${LOGIN_MAX} characters.`;
  return errors;
}

/** A plain-language message for a failed project request. */
export function projectErrorMessage(error: ApiError): string {
  switch (error.status) {
    case 404:
      return "This project no longer exists.";
    case 409:
      return error.detail ?? "This cannot be done right now.";
    case 422:
      return "Please check the highlighted fields.";
    case 0:
      return error.detail ?? "The Bug Hunter API cannot be reached.";
    case 503:
      return "The service is temporarily unavailable. Try again in a few seconds.";
    default:
      return "Something went wrong. Please try again.";
  }
}
