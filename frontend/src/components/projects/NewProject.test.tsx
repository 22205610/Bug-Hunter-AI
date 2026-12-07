import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { mockApiServer, problem, server, url } from "@/test/msw";
import { navigation } from "@/test/navigation";
import { fakeProjectsApi } from "@/test/projects-api";
import { renderWithApi } from "@/test/render";

import { NewProject } from "./NewProject";

vi.mock("next/navigation", () => import("@/test/navigation"));
mockApiServer();

let api: ReturnType<typeof fakeProjectsApi>;

beforeEach(() => {
  navigation.reset();
  api = fakeProjectsApi();
  server.use(...api.handlers);
});

async function fill(name: string, siteUrl: string, description = "") {
  const user = userEvent.setup();
  if (name) await user.type(screen.getByLabelText("Name"), name);
  if (siteUrl) await user.type(screen.getByLabelText("Site URL"), siteUrl);
  if (description) await user.type(screen.getByLabelText("Description (optional)"), description);
  await user.click(screen.getByRole("button", { name: "Create project" }));
}

describe("NewProject", () => {
  it("creates the project and opens it", async () => {
    renderWithApi(<NewProject />);
    await fill(" My shop ", "https://shop.example.com ", "Staging");

    await waitFor(() => expect(navigation.push).toHaveBeenCalledOnce());
    const [project] = api.db.values();
    expect(navigation.push).toHaveBeenCalledWith(`/projects/${project.id}`);
    expect(api.calls).toEqual([
      {
        method: "POST",
        path: "/api/projects",
        body: { name: "My shop", base_url: "https://shop.example.com", description: "Staging" },
      },
    ]);
  });

  it("sends no description when there is none", async () => {
    renderWithApi(<NewProject />);
    await fill("Shop", "https://shop.example.com");
    await waitFor(() => expect(api.calls).toHaveLength(1));
    expect(api.calls[0].body).toEqual({ name: "Shop", base_url: "https://shop.example.com" });
  });

  it.each(["ftp://x", "not a url"])("refuses %j before sending, in the words of US-4", async (bad) => {
    renderWithApi(<NewProject />);
    await fill("Shop", bad);
    expect(screen.getByLabelText("Site URL")).toHaveAccessibleDescription(
      expect.stringContaining("Enter an http(s) URL"),
    );
    expect(screen.getByLabelText("Site URL")).toHaveAttribute("aria-invalid", "true");
    expect(api.calls).toEqual([]);
  });

  it("needs a name", async () => {
    renderWithApi(<NewProject />);
    await fill("", "https://shop.example.com");
    expect(screen.getByLabelText("Name")).toHaveAccessibleDescription("Enter a name.");
    expect(api.calls).toEqual([]);
  });

  it("shows the API's field errors on their fields", async () => {
    server.use(
      http.post(url("/api/projects"), () =>
        HttpResponse.json(
          problem(422, "Validation failed", {
            errors: [{ field: "base_url", message: "Value error, enter an http(s) URL" }],
          }),
          { status: 422 },
        ),
      ),
    );
    renderWithApi(<NewProject />);
    await fill("Shop", "https://shop.example.com");
    expect(await screen.findByRole("alert")).toHaveTextContent("Please check the highlighted fields.");
    expect(screen.getByLabelText("Site URL")).toHaveAccessibleDescription(
      expect.stringContaining("enter an http(s) URL"),
    );
    expect(screen.getByLabelText("Site URL")).not.toHaveAccessibleDescription(
      expect.stringContaining("Value error"),
    );
    expect(navigation.push).not.toHaveBeenCalled();
  });
});
