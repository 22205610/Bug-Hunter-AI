import { act, renderHook, waitFor } from "@testing-library/react";
import { http, HttpResponse, delay } from "msw";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { API, mockApiServer, server, testQueryClient, url } from "@/test/msw";

import { ApiProvider } from "./api/provider";
import { CLOSE, RETRY_DELAYS_MS, liveUrl, useLiveRun, type SocketLike } from "./live";

mockApiServer();

const RUN = "3f1c2b8e-6a0d-4c7e-9b1a-2d4e6f8a0b1c";
const ts = "2026-12-07T10:00:00Z";
const event = (seq: number, type = "run.status", data: object = { status: "running" }) =>
  JSON.stringify({ run_id: RUN, seq, ts, type, data });

class FakeSocket implements SocketLike {
  onopen: SocketLike["onopen"] = null;
  onmessage: SocketLike["onmessage"] = null;
  onclose: SocketLike["onclose"] = null;
  onerror: SocketLike["onerror"] = null;
  closedWith: number | undefined;
  constructor(readonly url: string) {}
  close(code?: number) {
    this.closedWith = code;
  }
  open() {
    act(() => this.onopen?.({}));
  }
  send(data: string) {
    act(() => this.onmessage?.({ data }));
  }
  drop(code: number) {
    act(() => {
      this.onerror?.({});
      this.onclose?.({ code });
    });
  }
}

function setup() {
  const sockets: FakeSocket[] = [];
  const socket = (u: string) => {
    const s = new FakeSocket(u);
    sockets.push(s);
    return s;
  };
  const wrapper = ({ children }: { children: ReactNode }) => (
    <ApiProvider queryClient={testQueryClient()} options={{ baseUrl: API, cookies: () => "csrf_token=c" }}>
      {children}
    </ApiProvider>
  );
  const hook = renderHook(() => useLiveRun(RUN, { socket }), { wrapper });
  const last = () => sockets[sockets.length - 1];
  const afterSeqs = () => sockets.map((s) => new URL(s.url).searchParams.get("after_seq"));
  return { hook, sockets, last, afterSeqs };
}

afterEach(() => {
  vi.useRealTimers();
});

describe("liveUrl", () => {
  it.each([
    ["http://localhost:8000", `ws://localhost:8000/api/ws/runs/${RUN}?after_seq=0`],
    ["https://api.example.com/", `wss://api.example.com/api/ws/runs/${RUN}?after_seq=0`],
  ])("%s", (base, expected) => {
    expect(liveUrl(base, RUN, 0)).toBe(expected);
  });

  it("encodes the run id", () => {
    expect(liveUrl("http://a", "x/y", 5)).toBe("ws://a/api/ws/runs/x%2Fy?after_seq=5");
  });
});

describe("useLiveRun", () => {
  it("backs off 1, 2, 4, 8, then 10 s, and starts over once connected", () => {
    vi.useFakeTimers();
    const { hook, sockets, last } = setup();
    expect(hook.result.current.connection).toBe("connecting");
    for (const ms of [...RETRY_DELAYS_MS, 10000]) {
      const count = sockets.length;
      last().drop(1006);
      expect(hook.result.current.connection).toBe("reconnecting");
      act(() => vi.advanceTimersByTime(ms - 1));
      expect(sockets).toHaveLength(count);
      act(() => vi.advanceTimersByTime(1));
      expect(sockets).toHaveLength(count + 1);
    }
    last().open();
    expect(hook.result.current.connection).toBe("live");
    last().drop(1012);
    act(() => vi.advanceTimersByTime(1000));
    expect(hook.result.current.connection).toBe("reconnecting");
    expect(sockets.at(-1)?.onopen).not.toBeNull(); // the retry after 1 s again
  });

  it("reconnects at once when the browser is back online, from the last event", () => {
    vi.useFakeTimers();
    const { sockets, last, afterSeqs } = setup();
    last().open();
    last().send(event(1));
    last().drop(1006);
    act(() => {
      window.dispatchEvent(new Event("online"));
    });
    expect(afterSeqs()).toEqual(["0", "1"]);
    act(() => vi.advanceTimersByTime(1000)); // the pending retry was cancelled
    expect(sockets).toHaveLength(2);
    act(() => {
      window.dispatchEvent(new Event("online")); // already connected: nothing to do
    });
    expect(sockets).toHaveLength(2);
  });

  it("ignores messages that are not events, and skips events it cannot show", () => {
    const { hook, last } = setup();
    last().open();
    last().send("not json");
    last().send(JSON.stringify({ hello: 1 }));
    expect(hook.result.current.view.lastSeq).toBe(0);
    last().send(event(1, "run.paused", {})); // a type from a newer API
    last().send(event(2));
    expect(hook.result.current.view.lastSeq).toBe(2);
    expect(hook.result.current.view.status).toBe("running");
  });

  it("is unavailable when the origin is refused (1008)", () => {
    const { hook, last } = setup();
    last().drop(CLOSE.policy);
    expect(hook.result.current.connection).toBe("unavailable");
  });

  it("treats a 1000 before the run finished as a lost connection", () => {
    const { hook, last } = setup();
    last().drop(CLOSE.finished);
    expect(hook.result.current.connection).toBe("reconnecting");
  });

  it("holds back events while a gap is fetched, then applies all in order", async () => {
    server.use(
      http.get(url(`/api/runs/${RUN}/events`), async () => {
        await delay(30);
        return HttpResponse.json([JSON.parse(event(2)), { junk: true }]);
      }),
    );
    const { hook, last } = setup();
    last().open();
    last().send(event(1));
    last().send(event(3)); // 2 is missing
    expect(hook.result.current.view.lastSeq).toBe(1);
    last().send(event(4)); // arrives during the fetch
    await waitFor(() => expect(hook.result.current.view.lastSeq).toBe(4));
  });

  it("keeps what it has when the gap cannot be fetched", async () => {
    let asked = 0;
    server.use(
      http.get(url(`/api/runs/${RUN}/events`), () => {
        asked += 1;
        return HttpResponse.error();
      }),
    );
    const { hook, last } = setup();
    last().open();
    last().send(event(1));
    last().send(event(3));
    await waitFor(() => expect(asked).toBe(1));
    expect(hook.result.current.view.lastSeq).toBe(1);
  });

  it("closes its socket and stops when unmounted", () => {
    vi.useFakeTimers();
    const { hook, sockets, last } = setup();
    last().open();
    const socket = last();
    hook.unmount();
    expect(socket.closedWith).toBe(1000);
    socket.drop(1006); // the close that follows
    act(() => vi.advanceTimersByTime(20000));
    expect(sockets).toHaveLength(1);
  });

  it("does not reconnect after an unauthorised close if it unmounted meanwhile", async () => {
    let answered = false;
    server.use(
      http.get(url("/api/auth/me"), async () => {
        await delay(30);
        answered = true;
        return HttpResponse.json({});
      }),
    );
    const { hook, sockets, last } = setup();
    last().drop(CLOSE.unauthorized);
    hook.unmount();
    await waitFor(() => expect(answered).toBe(true));
    await new Promise((r) => setTimeout(r, 20));
    expect(sockets).toHaveLength(1);
  });
});
