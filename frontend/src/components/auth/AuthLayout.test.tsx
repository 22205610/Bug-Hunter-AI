import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AuthLayout } from "./AuthLayout";

describe("AuthLayout", () => {
  it("puts the form in the page's main region next to what the product does", () => {
    render(
      <AuthLayout>
        <form aria-label="Sign in" />
      </AuthLayout>,
    );
    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "main");
    expect(screen.getByRole("form", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByText("Five kinds of bugs")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Bug Hunter" })[0]).toHaveAttribute("href", "/");
  });
});
