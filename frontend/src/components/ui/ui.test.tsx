import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Button } from "./Button";
import { FormError } from "./FormError";
import { TextField } from "./TextField";

describe("TextField", () => {
  it("is labelled and plain without hint or error", () => {
    render(<TextField label="Name" />);
    const input = screen.getByLabelText("Name");
    expect(input).not.toHaveAttribute("aria-invalid");
    expect(input).not.toHaveAttribute("aria-describedby");
  });

  it("ties its hint and error to the input", () => {
    render(<TextField label="URL" hint="Starts with https://" error="Enter a URL." />);
    const input = screen.getByLabelText("URL");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("Starts with https:// Enter a URL.");
  });
});

describe("Button", () => {
  it("is a plain button by default, so it never submits a form by accident", () => {
    render(<Button>Go</Button>);
    expect(screen.getByRole("button", { name: "Go" })).toHaveAttribute("type", "button");
  });

  it("is disabled and busy while busy", () => {
    render(<Button busy variant="secondary">Save</Button>);
    const button = screen.getByRole("button", { name: "Save" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
  });
});

describe("FormError", () => {
  it("is an alert with the message, or nothing", () => {
    const { rerender } = render(<FormError message="Broken." />);
    expect(screen.getByRole("alert")).toHaveTextContent("Broken.");
    rerender(<FormError message={null} />);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
