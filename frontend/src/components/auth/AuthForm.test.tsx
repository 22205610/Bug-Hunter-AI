import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { problem, server, url, USER, mockApiServer } from "@/test/msw";
import { navigation } from "@/test/navigation";
import { renderWithApi } from "@/test/render";

import { AuthForm, validate } from "./AuthForm";

vi.mock("next/navigation", () => import("@/test/navigation"));
mockApiServer();

const PASSWORD = "correct-horse-battery";
const unauthorized = () => HttpResponse.json(problem(401, "Unauthorized"), { status: 401 });

beforeEach(() => {
  navigation.reset();
  server.use(
    http.get(url("/api/auth/me"), unauthorized),
    http.post(url("/api/auth/refresh"), unauthorized),
  );
});

async function fill(email: string, password: string) {
  const user = userEvent.setup();
  if (email) await user.type(screen.getByLabelText("Email"), email);
  if (password) await user.type(screen.getByLabelText("Password"), password);
  return user;
}

describe("validate", () => {
  it.each([
    ["login", "", "", { email: "Enter your email address.", password: "Enter your password." }],
    ["login", "ada", "x", { email: "Enter a valid email address, like name@example.com." }],
    ["login", "ada@example.com", "short", {}],
    ["register", "ada@example.com", "short", { password: "Use at least 10 characters." }],
    ["register", "ada@example.com", "x".repeat(129), { password: "Use at most 128 characters." }],
    ["register", `${"a".repeat(250)}@example.com`, PASSWORD, { email: "Enter a valid email address, like name@example.com." }],
    ["register", " ada@example.com ", PASSWORD, {}],
  ] as const)("%s %j %j", (mode, email, password, errors) => {
    expect(validate(mode, email, password)).toEqual(errors);
  });
});

describe("sign in", () => {
  it("signs in and goes to the page the user came from", async () => {
    let sent: unknown;
    server.use(
      http.post(url("/api/auth/login"), async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(USER);
      }),
    );
    navigation.search = "next=%2Fprojects%2Fp1";
    renderWithApi(<AuthForm mode="login" />);

    const user = await fill(" ada@example.com", PASSWORD);
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/projects/p1"));
    expect(sent).toEqual({ email: "ada@example.com", password: PASSWORD });
  });

  it("shows field errors and sends nothing when the form is incomplete", async () => {
    let sent = 0;
    server.use(
      http.post(url("/api/auth/login"), () => {
        sent += 1;
        return HttpResponse.json(USER);
      }),
    );
    renderWithApi(<AuthForm mode="login" />);

    const user = await fill("not-an-email", "");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    const email = screen.getByLabelText("Email");
    expect(email).toHaveAttribute("aria-invalid", "true");
    expect(email).toHaveAccessibleDescription("Enter a valid email address, like name@example.com.");
    expect(screen.getByLabelText("Password")).toHaveAccessibleDescription("Enter your password.");
    expect(sent).toBe(0);
  });

  it("says the email or password is wrong, without saying which", async () => {
    server.use(http.post(url("/api/auth/login"), unauthorized));
    renderWithApi(<AuthForm mode="login" />);

    const user = await fill("ada@example.com", PASSWORD);
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password.");
    expect(navigation.replace).not.toHaveBeenCalled();
  });

  it("says how long to wait after too many attempts", async () => {
    server.use(
      http.post(url("/api/auth/login"), () =>
        HttpResponse.json(problem(429, "Too many requests"), { status: 429, headers: { "Retry-After": "45" } }),
      ),
    );
    renderWithApi(<AuthForm mode="login" />);
    const user = await fill("ada@example.com", PASSWORD);
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Try again in 45 seconds.");
  });

  it("is busy while the request runs", async () => {
    let release = () => {};
    server.use(
      http.post(url("/api/auth/login"), async () => {
        await new Promise<void>((r) => (release = r));
        return HttpResponse.json(USER);
      }),
    );
    renderWithApi(<AuthForm mode="login" />);
    const user = await fill("ada@example.com", PASSWORD);
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    const button = await screen.findByRole("button", { name: "Signing in…" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    release();
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/projects"));
  });

  it("sends a signed-in user straight on, never to another site", async () => {
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.json(USER)));
    navigation.search = "next=%2F%2Fevil.example";
    renderWithApi(<AuthForm mode="login" />);
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/projects"));
  });

  it("links to registration, keeping where to go next", () => {
    navigation.search = "next=%2Fruns%2Fr1";
    renderWithApi(<AuthForm mode="login" />);
    expect(screen.getByRole("link", { name: "Create one" })).toHaveAttribute("href", "/register?next=%2Fruns%2Fr1");
  });
});

describe("register", () => {
  it("creates the account and signs in", async () => {
    server.use(http.post(url("/api/auth/register"), () => HttpResponse.json(USER, { status: 201 })));
    renderWithApi(<AuthForm mode="register" />);

    expect(screen.getByLabelText("Password")).toHaveAccessibleDescription("At least 10 characters.");
    expect(screen.getByLabelText("Password")).toHaveAttribute("autocomplete", "new-password");
    const user = await fill("ada@example.com", PASSWORD);
    await user.click(screen.getByRole("button", { name: "Create account" }));

    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/projects"));
  });

  it("refuses a short password before sending it", async () => {
    let sent = 0;
    server.use(
      http.post(url("/api/auth/register"), () => {
        sent += 1;
        return HttpResponse.json(USER);
      }),
    );
    renderWithApi(<AuthForm mode="register" />);
    const user = await fill("ada@example.com", "short");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(screen.getByLabelText("Password")).toHaveAccessibleDescription(
      "At least 10 characters. Use at least 10 characters.",
    );
    expect(sent).toBe(0);
  });

  it("says when the email is already registered", async () => {
    server.use(
      http.post(url("/api/auth/register"), () =>
        HttpResponse.json(problem(409, "Conflict"), { status: 409 }),
      ),
    );
    renderWithApi(<AuthForm mode="register" />);
    const user = await fill("ada@example.com", PASSWORD);
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This email is already registered.");
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login");
  });
});
