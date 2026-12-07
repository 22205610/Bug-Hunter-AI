import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { mockApiServer, problem, server, url } from "@/test/msw";
import { navigation } from "@/test/navigation";
import { fakeProjectsApi } from "@/test/projects-api";
import { renderWithApi } from "@/test/render";

import { CONSENT_LABEL } from "./ConsentSection";
import { ProjectDetail } from "./ProjectDetail";

vi.mock("next/navigation", () => import("@/test/navigation"));
mockApiServer();

let api: ReturnType<typeof fakeProjectsApi>;
const PASSWORD = "site-secret-123";

beforeEach(() => {
  navigation.reset();
  api = fakeProjectsApi();
  server.use(...api.handlers);
});

function open(fields: Parameters<typeof api.add>[0] = { name: "Shop", base_url: "https://shop.example" }) {
  const project = api.add(fields);
  navigation.params = { projectId: project.id };
  renderWithApi(<ProjectDetail />);
  return project;
}

const section = (name: string) => screen.getByRole("region", { name: new RegExp(name) });

describe("the project page", () => {
  it("shows the project", async () => {
    open({ name: "Shop", base_url: "https://shop.example", description: "Staging\nserver" });
    expect(await screen.findByRole("heading", { level: 1, name: "Shop" })).toBeInTheDocument();
    expect(screen.getByText("https://shop.example")).toBeInTheDocument();
    expect(screen.getByText(/Staging/, { selector: "p" })).toBeInTheDocument();
    expect(screen.getByText(/^Created /)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← All projects" })).toHaveAttribute("href", "/projects");
  });

  it("says when the project does not exist (or is someone else's)", async () => {
    navigation.params = { projectId: crypto.randomUUID() };
    renderWithApi(<ProjectDetail />);
    expect(await screen.findByRole("heading", { name: "Project not found" })).toBeInTheDocument();
  });

  it("treats a malformed id as not found", async () => {
    server.use(
      http.get(url("/api/projects/:id"), () => HttpResponse.json(problem(422, "Invalid"), { status: 422 })),
    );
    navigation.params = { projectId: "nope" };
    renderWithApi(<ProjectDetail />);
    expect(await screen.findByRole("heading", { name: "Project not found" })).toBeInTheDocument();
  });

  it("offers a retry when the project cannot be loaded", async () => {
    let calls = 0;
    const project = api.add({ name: "Shop", base_url: "https://shop.example" });
    server.use(
      http.get(url("/api/projects/:id"), () => {
        calls += 1;
        return calls === 1 ? HttpResponse.error() : HttpResponse.json(project);
      }),
    );
    navigation.params = { projectId: project.id };
    renderWithApi(<ProjectDetail />);
    expect(await screen.findByRole("heading", { name: "Project unavailable" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Shop" })).toBeInTheDocument();
  });
});

describe("testing permission (US-6)", () => {
  it("must be ticked, then is recorded with the time", async () => {
    const project = open();
    await screen.findByRole("heading", { level: 1 });
    const consent = section("Testing permission");
    expect(within(consent).getByText("Needed before a run")).toBeInTheDocument();

    await userEvent.click(within(consent).getByRole("button", { name: "Confirm permission" }));
    expect(within(consent).getByRole("checkbox")).toHaveAccessibleDescription("Tick the box to confirm.");
    expect(api.calls).toEqual([]);

    await userEvent.click(within(consent).getByRole("checkbox", { name: new RegExp(CONSENT_LABEL) }));
    await userEvent.click(within(consent).getByRole("button", { name: "Confirm permission" }));

    expect(await within(consent).findByText("Confirmed")).toBeInTheDocument();
    expect(within(consent).getByText(/You confirmed that you may test https:\/\/shop.example on /)).toBeInTheDocument();
    expect(api.calls).toEqual([
      { method: "POST", path: `/api/projects/${project.id}/consent`, body: { confirmed: true } },
    ]);
  });

  it("uses the wording of US-6", () => {
    expect(CONSENT_LABEL).toBe("I own this site or have permission to test it");
  });
});

describe("site login (US-5)", () => {
  it("is saved, then shown with the password masked and never sent back", async () => {
    const project = open();
    await screen.findByRole("heading", { level: 1 });
    const login = section("Site login");
    const user = userEvent.setup();

    await user.click(within(login).getByRole("button", { name: "Save login" }));
    expect(within(login).getByLabelText("Username or email on the site")).toHaveAccessibleDescription(
      "Enter the username or email for the site.",
    );
    expect(api.calls).toEqual([]);

    await user.type(within(login).getByLabelText("Username or email on the site"), "qa@shop.example");
    await user.type(within(login).getByLabelText("Password on the site"), PASSWORD);
    await user.click(within(login).getByRole("button", { name: "Save login" }));

    expect(await within(login).findByText("qa@shop.example")).toBeInTheDocument();
    expect(within(login).getByText("Saved")).toBeInTheDocument();
    expect(within(login).getByText("hidden")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(PASSWORD);
    expect(screen.queryByDisplayValue(PASSWORD)).not.toBeInTheDocument();
    expect(api.calls).toEqual([
      {
        method: "PUT",
        path: `/api/projects/${project.id}/credentials`,
        body: { username: "qa@shop.example", password: PASSWORD },
      },
    ]);
  });

  it("is not saved in the browser's password manager for this app", async () => {
    open();
    await screen.findByRole("heading", { level: 1 });
    expect(screen.getByLabelText("Password on the site")).toHaveAttribute("autocomplete", "off");
    expect(screen.getByLabelText("Password on the site")).toHaveAttribute("type", "password");
  });

  it("can be replaced (cancel keeps it) and removed", async () => {
    const project = open({
      name: "Shop",
      base_url: "https://shop.example",
      has_credentials: true,
      credentials_username: "old@shop.example",
    });
    await screen.findByRole("heading", { level: 1 });
    const login = section("Site login");
    const user = userEvent.setup();

    await user.click(within(login).getByRole("button", { name: "Replace login" }));
    expect(within(login).getByLabelText("Username or email on the site")).toHaveValue("old@shop.example");
    expect(within(login).getByLabelText("Password on the site")).toHaveValue("");
    await user.click(within(login).getByRole("button", { name: "Cancel" }));
    expect(within(login).getByText("old@shop.example")).toBeInTheDocument();

    await user.click(within(login).getByRole("button", { name: "Remove login" }));
    expect(await within(login).findByRole("button", { name: "Save login" })).toBeInTheDocument();
    expect(api.db.get(project.id)?.has_credentials).toBe(false);
  });
});

describe("details (US-4)", () => {
  it("sends only what changed", async () => {
    const project = open({ name: "Shop", base_url: "https://shop.example", description: "Old" });
    await screen.findByRole("heading", { level: 1 });
    const details = section("Details");
    const user = userEvent.setup();

    const name = within(details).getByLabelText("Name");
    await user.clear(name);
    await user.type(name, "Better shop");
    await user.clear(within(details).getByLabelText("Description (optional)"));
    await user.click(within(details).getByRole("button", { name: "Save changes" }));

    expect(await within(details).findByText("Changes saved.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Better shop" })).toBeInTheDocument();
    expect(api.calls).toEqual([
      { method: "PATCH", path: `/api/projects/${project.id}`, body: { name: "Better shop", description: "" } },
    ]);
  });

  it("sends nothing when nothing changed", async () => {
    open();
    await screen.findByRole("heading", { level: 1 });
    await userEvent.click(within(section("Details")).getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Changes saved.")).toBeInTheDocument();
    expect(api.calls).toEqual([]);
  });

  it("warns that a new URL clears the permission, and a new site the login too", async () => {
    open({
      name: "Shop",
      base_url: "https://shop.example",
      has_consent: true,
      has_credentials: true,
      credentials_username: "qa",
    });
    await screen.findByRole("heading", { level: 1 });
    const details = section("Details");
    const field = within(details).getByLabelText("Site URL");
    const user = userEvent.setup();

    expect(field).toHaveAccessibleDescription("The agent stays on this site (same scheme, host and port).");
    await user.type(field, "/shop");
    expect(field).toHaveAccessibleDescription(expect.stringMatching(/^Saving a new URL clears the testing permission/));

    await user.clear(field);
    await user.type(field, "https://other.example");
    expect(field).toHaveAccessibleDescription(expect.stringContaining("removes the saved login"));

    await user.click(within(details).getByRole("button", { name: "Save changes" }));
    expect(await within(section("Testing permission")).findByText("Needed before a run")).toBeInTheDocument();
    expect(within(section("Site login")).queryByText("Saved")).not.toBeInTheDocument();
  });

  it("refuses a bad URL before sending", async () => {
    open();
    await screen.findByRole("heading", { level: 1 });
    const details = section("Details");
    const field = within(details).getByLabelText("Site URL");
    await userEvent.clear(field);
    await userEvent.type(field, "ftp://x");
    await userEvent.click(within(details).getByRole("button", { name: "Save changes" }));
    expect(field).toHaveAccessibleDescription(expect.stringContaining("Enter an http(s) URL"));
    expect(api.calls).toEqual([]);
  });
});

describe("deleting (US-4)", () => {
  it("asks once more, naming what goes with it, then deletes", async () => {
    const project = open();
    await screen.findByRole("heading", { level: 1 });
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Delete project…" }));
    const question = screen.getByRole("group", { name: /Delete Shop with all its runs, bugs and screenshots/ });
    expect(question).toHaveFocus();
    await user.click(within(question).getByRole("button", { name: "Yes, delete it" }));

    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/projects?deleted=1"));
    expect(api.db.has(project.id)).toBe(false);
  });

  it("can be cancelled", async () => {
    const project = open();
    await screen.findByRole("heading", { level: 1 });
    await userEvent.click(screen.getByRole("button", { name: "Delete project…" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: "Delete project…" })).toBeInTheDocument();
    expect(api.db.has(project.id)).toBe(true);
  });

  it("says when deleting fails", async () => {
    server.use(
      http.delete(url("/api/projects/:id"), () => HttpResponse.json(problem(503, "Unavailable"), { status: 503 })),
    );
    open();
    await screen.findByRole("heading", { level: 1 });
    await userEvent.click(screen.getByRole("button", { name: "Delete project…" }));
    await userEvent.click(screen.getByRole("button", { name: "Yes, delete it" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("temporarily unavailable");
    expect(navigation.replace).not.toHaveBeenCalled();
  });
});
