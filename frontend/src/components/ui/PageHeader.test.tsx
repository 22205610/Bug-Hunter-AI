import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CardHeading, PageHeader } from "./PageHeader";

describe("PageHeader", () => {
  it("has the page's h1, a way back, details and actions; the icon is hidden from screen readers", () => {
    const { container } = render(
      <PageHeader back={{ href: "/projects", label: "All projects" }} icon="globe" eyebrow="Project" title="Demo shop" actions={<button>Act</button>}>
        <p>http://demo-site:8080</p>
      </PageHeader>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Demo shop" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← All projects" })).toHaveAttribute("href", "/projects");
    expect(screen.getByText("Project")).toBeInTheDocument();
    expect(screen.getByText("http://demo-site:8080")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Act" })).toBeInTheDocument();
    for (const svg of container.querySelectorAll("svg")) expect(svg).toHaveAttribute("aria-hidden", "true");
  });

  it("works with a title alone", () => {
    render(<PageHeader title="Run" />);
    expect(screen.getByRole("heading", { level: 1, name: "Run" })).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});

describe("CardHeading", () => {
  it("is an h2 with the given id, its name without the icon", () => {
    render(
      <CardHeading id="runs-heading" icon="play" title="Runs">
        <span>extra</span>
      </CardHeading>,
    );
    const heading = screen.getByRole("heading", { level: 2, name: "Runs" });
    expect(heading).toHaveAttribute("id", "runs-heading");
    expect(screen.getByText("extra")).toBeInTheDocument();
  });
});
