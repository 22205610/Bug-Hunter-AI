import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { problem, server, url, USER, mockApiServer } from "@/test/msw";
import { navigation } from "@/test/navigation";
import { renderWithApi } from "@/test/render";

import { AppShell } from "./AppShell";
import { AuthGuard } from "./AuthGuard";

vi.mock("next/navigation", () => import("@/test/navigation"));
mockApiServer();

const unauthorized = () => HttpResponse.json(problem(401, "Unauthorized"), { status: 401 });

beforeEach(() => navigation.reset());

function renderApp() {
  return renderWithApi(
    <AuthGuard>
      <AppShell>
        <p>Secret projects</p>
      </AppShell>
    </AuthGuard>,
  );
}

describe("AuthGuard", () => {
  it("sends a visitor to sign in, then back here", async () => {
    server.use(
      http.get(url("/api/auth/me"), unauthorized),
      http.post(url("/api/auth/refresh"), unauthorized),
    );
    navigation.pathname = "/projects/p1";
    renderApp();

    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/login?next=%2Fprojects%2Fp1"));
    expect(screen.queryByText("Secret projects")).not.toBeInTheDocument();
  });

  it("shows a loading state while it asks who is signed in", async () => {
    // Answered late, not never: a request left pending would leak into the next test.
    server.use(
      http.get(url("/api/auth/me"), async () => {
        await delay(50);
        return HttpResponse.json(USER);
      }),
    );
    renderApp();
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    expect(await screen.findByText("Secret projects")).toBeInTheDocument();
  });

  it("offers a retry when the API cannot answer", async () => {
    let calls = 0;
    server.use(
      http.get(url("/api/auth/me"), () => {
        calls += 1;
        return calls === 1 ? HttpResponse.error() : HttpResponse.json(USER);
      }),
    );
    renderApp();

    expect(await screen.findByRole("alert")).toHaveTextContent("cannot be reached");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("Secret projects")).toBeInTheDocument();
    expect(navigation.replace).not.toHaveBeenCalled();
  });
});

describe("AppShell", () => {
  it("shows the page with navigation, the account and a skip link", async () => {
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.json(USER)));
    renderApp();

    expect(await screen.findByText("Secret projects")).toBeInTheDocument();
    expect(screen.getByText(USER.email)).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute("href", "#main");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
  });

  it("signs out, and the guard then sends the user to sign in", async () => {
    let csrf: string | null = null;
    server.use(
      http.get(url("/api/auth/me"), () => HttpResponse.json(USER)),
      http.post(url("/api/auth/logout"), ({ request }) => {
        csrf = request.headers.get("X-CSRF-Token");
        return new HttpResponse(null, { status: 204 });
      }),
    );
    navigation.pathname = "/projects";
    renderApp();

    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));

    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/login?next=%2Fprojects"));
    expect(csrf).toBe("csrf-1");
    expect(screen.queryByText("Secret projects")).not.toBeInTheDocument();
  });

  it("says so when signing out fails", async () => {
    server.use(
      http.get(url("/api/auth/me"), () => HttpResponse.json(USER)),
      http.post(url("/api/auth/logout"), () =>
        HttpResponse.json(problem(503, "Unavailable"), { status: 503, headers: { "Retry-After": "5" } }),
      ),
    );
    renderApp();
    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("temporarily unavailable");
    expect(screen.getByText("Secret projects")).toBeInTheDocument();
  });

  it("opens and closes the menu on small screens, and marks the current page", async () => {
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.json(USER)));
    navigation.pathname = "/runs/r1";
    renderApp();
    await screen.findByText("Secret projects");

    expect(screen.getByRole("link", { name: "Projects" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "New project" })).not.toHaveAttribute("aria-current");
    const toggle = screen.getByRole("button", { name: "Open menu" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    expect(screen.getByRole("button", { name: "Close menu" })).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(screen.getByRole("button", { name: "Close menu" }));
    expect(screen.getByRole("button", { name: "Open menu" })).toHaveAttribute("aria-expanded", "false");
  });

  it("marks New project on its own page", async () => {
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.json(USER)));
    navigation.pathname = "/projects/new";
    renderApp();
    await screen.findByText("Secret projects");
    expect(screen.getByRole("link", { name: "New project" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Projects" })).not.toHaveAttribute("aria-current");
  });
});
