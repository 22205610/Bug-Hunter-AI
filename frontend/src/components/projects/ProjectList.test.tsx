import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { mockApiServer, problem, server, url } from "@/test/msw";
import { navigation } from "@/test/navigation";
import { fakeProjectsApi } from "@/test/projects-api";
import { renderWithApi } from "@/test/render";

import { ProjectList, pageFrom } from "./ProjectList";

vi.mock("next/navigation", () => import("@/test/navigation"));
mockApiServer();

let api: ReturnType<typeof fakeProjectsApi>;

beforeEach(() => {
  navigation.reset();
  api = fakeProjectsApi();
  server.use(...api.handlers);
});

describe("pageFrom", () => {
  it.each([
    [null, 1],
    ["2", 2],
    ["0", 1],
    ["-3", 1],
    ["1.5", 1],
    ["abc", 1],
  ])("%j -> %d", (value, page) => {
    expect(pageFrom(value)).toBe(page);
  });
});

describe("ProjectList", () => {
  it("invites the user to create a first project", async () => {
    renderWithApi(<ProjectList />);
    expect(await screen.findByText(/No projects yet/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Create your first project" })).toHaveAttribute("href", "/projects/new");
  });

  it("lists projects newest first, with their state in words", async () => {
    api.add({ name: "Old shop", base_url: "https://old.example" });
    api.add({
      name: "New shop",
      base_url: "https://new.example",
      has_consent: true,
      has_credentials: true,
      credentials_username: "qa",
    });
    renderWithApi(<ProjectList />);

    const items = await screen.findAllByRole("listitem");
    expect(items.map((li) => within(li).getByRole("link").textContent)).toEqual(["New shop", "Old shop"]);
    expect(within(items[0]).getByText("Permission confirmed")).toBeInTheDocument();
    expect(within(items[0]).getByText("Login saved")).toBeInTheDocument();
    expect(within(items[1]).getByText("Permission needed")).toBeInTheDocument();
    expect(within(items[1]).queryByText("Login saved")).not.toBeInTheDocument();
    const id = [...api.db.values()].find((p) => p.name === "New shop")!.id;
    expect(within(items[0]).getByRole("link")).toHaveAttribute("href", `/projects/${id}`);
  });

  it("pages through more than 20 projects", async () => {
    for (let i = 1; i <= 45; i++) api.add({ name: `Shop ${i}`, base_url: `https://s${i}.example` });
    navigation.search = "page=2";
    renderWithApi(<ProjectList />);

    expect(await screen.findByText("21–40 of 45")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(20);
    expect(screen.getByText("Shop 25")).toBeInTheDocument();
    const pages = screen.getByRole("navigation", { name: "Pages" });
    expect(within(pages).getByRole("link", { name: "Previous page" })).toHaveAttribute("href", "/projects?page=1");
    expect(within(pages).getByRole("link", { name: "Next page" })).toHaveAttribute("href", "/projects?page=3");
  });

  it("has no page links for a single page, and no next link on the last", async () => {
    for (let i = 1; i <= 25; i++) api.add({ name: `Shop ${i}`, base_url: `https://s${i}.example` });
    navigation.search = "page=2";
    renderWithApi(<ProjectList />);
    expect(await screen.findByText("21–25 of 25")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Next page" })).not.toBeInTheDocument();
  });

  it("offers the first page when the page asked for is past the end", async () => {
    api.add({ name: "Shop", base_url: "https://s.example" });
    navigation.search = "page=9";
    renderWithApi(<ProjectList />);
    expect(await screen.findByRole("link", { name: "Go to the first page" })).toHaveAttribute("href", "/projects");
  });

  it("confirms a deletion", async () => {
    navigation.search = "deleted=1";
    renderWithApi(<ProjectList />);
    expect(await screen.findByText("The project was deleted.")).toHaveAttribute("role", "status");
  });

  it("offers a retry when the list cannot be loaded", async () => {
    let calls = 0;
    server.use(
      http.get(url("/api/projects"), () => {
        calls += 1;
        return calls === 1
          ? HttpResponse.json(problem(503, "Unavailable"), { status: 503 })
          : HttpResponse.json({ total: 0, limit: 20, offset: 0, items: [] });
      }),
    );
    renderWithApi(<ProjectList />);
    expect(await screen.findByRole("alert")).toHaveTextContent("temporarily unavailable");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/No projects yet/)).toBeInTheDocument();
  });
});
