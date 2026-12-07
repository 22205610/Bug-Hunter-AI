import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BackendStatus } from "./BackendStatus";

describe("BackendStatus", () => {
  it("shows a loading message first", () => {
    render(<BackendStatus check={() => new Promise(() => {})} />);

    expect(screen.getByRole("status")).toHaveTextContent("Checking backend");
  });

  it("shows version and environment when the backend is online", async () => {
    const check = async () => ({ status: "ok" as const, version: "0.1.0", environment: "test" as const });
    render(<BackendStatus check={check} />);

    expect(await screen.findByText(/Backend online · v0.1.0 \(test\)/)).toBeInTheDocument();
  });

  it("shows the error message when the backend is unreachable", async () => {
    const check = async () => {
      throw new Error("HTTP 503");
    };
    render(<BackendStatus check={check} />);

    expect(await screen.findByText("Backend unreachable: HTTP 503")).toBeInTheDocument();
  });

  it("handles non-Error rejections", async () => {
    const check = () => Promise.reject("boom");
    render(<BackendStatus check={check} />);

    expect(await screen.findByText("Backend unreachable: boom")).toBeInTheDocument();
  });
});
