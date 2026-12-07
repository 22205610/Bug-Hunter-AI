import { describe, expect, it, vi } from "vitest";

import { fetchHealth } from "./health";

function mockFetch(body: unknown, init: { status?: number } = {}) {
  return vi.fn(async () => new Response(JSON.stringify(body), { status: init.status ?? 200 }));
}

describe("fetchHealth", () => {
  it("returns the parsed health payload", async () => {
    const payload = { status: "ok", version: "0.1.0", environment: "test" };
    const fetchImpl = mockFetch(payload);

    await expect(fetchHealth("http://api.test", fetchImpl)).resolves.toEqual(payload);
    expect(fetchImpl).toHaveBeenCalledWith("http://api.test/api/health", { cache: "no-store" });
  });

  it("strips trailing slashes from the base URL", async () => {
    const fetchImpl = mockFetch({ status: "ok", version: "1", environment: "test" });

    await fetchHealth("http://api.test//", fetchImpl);

    expect(fetchImpl).toHaveBeenCalledWith("http://api.test/api/health", expect.anything());
  });

  it("throws on non-2xx responses", async () => {
    await expect(fetchHealth("http://api.test", mockFetch({}, { status: 503 }))).rejects.toThrow(
      "HTTP 503",
    );
  });

  it.each([null, "ok", { status: "down", version: "1", environment: "test" }, { status: "ok" }, { status: "ok", version: "1", environment: "x" }])(
    "rejects an unexpected body: %j",
    async (body) => {
      await expect(fetchHealth("http://api.test", mockFetch(body))).rejects.toThrow(
        "unexpected response",
      );
    },
  );

  it("propagates network errors", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });

    await expect(fetchHealth("http://api.test", fetchImpl)).rejects.toThrow("Failed to fetch");
  });
});
