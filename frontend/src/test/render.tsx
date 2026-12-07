import type { QueryClient } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";

import { ApiProvider } from "@/lib/api/provider";

import { API, testQueryClient } from "./msw";

/** Renders inside the real providers, against the mock API, with the given CSRF cookie. */
export function renderWithApi(
  ui: ReactElement,
  { queryClient = testQueryClient(), cookies = "csrf_token=csrf-1" } = {},
): { queryClient: QueryClient } & ReturnType<typeof render> {
  const result = render(
    <ApiProvider queryClient={queryClient} options={{ baseUrl: API, cookies: () => cookies }}>
      {ui}
    </ApiProvider>,
  );
  return { queryClient, ...result };
}
