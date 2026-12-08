import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ToastProvider, useToast } from "./Toast";

function Saver({ message = "Saved" }: { message?: string }) {
  const toast = useToast();
  return <button onClick={() => toast(message)}>Save</button>;
}

afterEach(() => vi.useRealTimers());

describe("toasts", () => {
  it("shows a confirmation in a polite live region, then hides it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(
      <ToastProvider>
        <Saver message="Run started" />
      </ToastProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    const toast = screen.getByText("Run started");
    expect(toast.closest("[aria-live]")).toHaveAttribute("aria-live", "polite");
    act(() => vi.advanceTimersByTime(4000));
    expect(screen.queryByText("Run started")).not.toBeInTheDocument();
  });

  it("keeps at most three at a time", async () => {
    render(
      <ToastProvider>
        <Saver />
      </ToastProvider>,
    );
    for (let i = 0; i < 5; i++) await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getAllByText("Saved")).toHaveLength(3);
  });

  it("does nothing outside a provider", async () => {
    render(<Saver />);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });
});
