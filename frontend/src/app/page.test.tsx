import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import Home from "./page";

describe("Home page", () => {
  it("renders the product heading and backend status", () => {
    render(<Home />);

    expect(screen.getByRole("heading", { level: 1, name: "Bug Hunter" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toBeInTheDocument();
  });
});
