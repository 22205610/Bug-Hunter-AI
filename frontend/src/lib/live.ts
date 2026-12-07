"use client";

/**
 * Follows a run's live events over its WebSocket (FR-27, ADR 0006, US-23).
 *
 * - Connects with `?after_seq=` the last event applied, so the API replays exactly what is
 *   missing: on first open everything, after a reconnect only what was missed.
 * - Closed by the API with 1000 after `run.finished`: done. 4404: not this user's run (or gone).
 *   4401: the session expired; one request through the API client refreshes it, then reconnect.
 *   Anything else (network, API restart): reconnect after 1, 2, 4, 8, then every 10 s, or at
 *   once when the browser comes back online.
 * - An event after a gap is held back while the gap is fetched from `GET /events`.
 */

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { unwrap } from "./api/client";
import { useApi } from "./api/provider";
import { EMPTY, applyEvents, readEvent, type Incoming, type LiveState } from "./live-events";
import { runKeys } from "./runs";

export type Connection = "connecting" | "live" | "reconnecting" | "ended" | "unavailable";

/** What the hook needs of a WebSocket (the browser's, or a fake in tests). */
export type SocketLike = {
  onopen: ((event: unknown) => void) | null;
  onmessage: ((event: { data: unknown }) => void) | null;
  onclose: ((event: { code: number }) => void) | null;
  onerror: ((event: unknown) => void) | null;
  close: (code?: number) => void;
};

export const CLOSE = { finished: 1000, policy: 1008, unauthorized: 4401, notFound: 4404 } as const;
export const RETRY_DELAYS_MS = [1000, 2000, 4000, 8000, 10000];

export function liveUrl(baseUrl: string, runId: string, afterSeq: number): string {
  const url = new URL(`/api/ws/runs/${encodeURIComponent(runId)}`, baseUrl);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  url.searchParams.set("after_seq", String(afterSeq));
  return url.toString();
}

export function useLiveRun(
  runId: string,
  { socket = (url: string) => new WebSocket(url) as unknown as SocketLike }: { socket?: (url: string) => SocketLike } = {},
) {
  const { client, baseUrl } = useApi();
  const queryClient = useQueryClient();
  const [view, setView] = useState<LiveState>(EMPTY);
  const [connection, setConnection] = useState<Connection>("connecting");
  const factory = useRef(socket);

  useEffect(() => {
    let state = EMPTY;
    let ws: SocketLike | null = null;
    let stopped = false;
    let attempt = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let filling = false;
    let held: Incoming[] = [];

    function commit(next: LiveState) {
      const justFinished = !state.finished && next.finished;
      state = next;
      setView(next);
      // The summary (counts, times) is the run resource: refresh it as soon as the run ends.
      if (justFinished) void queryClient.invalidateQueries({ queryKey: runKeys.one(runId) });
    }

    async function fillGap() {
      filling = true;
      try {
        const missed = await unwrap(
          client.GET("/api/runs/{runId}/events", {
            params: { path: { runId }, query: { after_seq: state.lastSeq } },
          }),
        );
        const events = (missed as unknown[]).map(readEvent).filter((e): e is Incoming => e !== null);
        commit(applyEvents(state, [...events, ...held]).state);
      } catch {
        // The next reconnect replays from lastSeq anyway.
      } finally {
        held = [];
        filling = false;
      }
    }

    function receive(raw: unknown) {
      let event: Incoming | null = null;
      try {
        event = readEvent(JSON.parse(String(raw)));
      } catch {
        return;
      }
      if (!event || stopped) return;
      if (filling) {
        held.push(event);
        return;
      }
      const { state: next, missing } = applyEvents(state, [event]);
      commit(next);
      if (missing) {
        held.push(event);
        void fillGap();
      }
    }

    function retry() {
      setConnection("reconnecting");
      const delay = RETRY_DELAYS_MS[Math.min(attempt, RETRY_DELAYS_MS.length - 1)];
      attempt += 1;
      timer = setTimeout(connect, delay);
    }

    async function closed(code: number) {
      ws = null;
      if (stopped) return;
      if (code === CLOSE.finished && state.finished) {
        setConnection("ended");
        return;
      }
      if (code === CLOSE.notFound || code === CLOSE.policy) {
        setConnection("unavailable");
        return;
      }
      if (code === CLOSE.unauthorized) {
        // Any API request refreshes an expired session (client.ts); if that fails the session is
        // over and the app sends the user to sign in.
        const me = await client.GET("/api/auth/me").catch(() => null);
        if (stopped) return;
        if (me?.response.ok) {
          connect();
        } else {
          setConnection("unavailable");
        }
        return;
      }
      retry();
    }

    function connect() {
      if (stopped) return;
      clearTimeout(timer);
      setConnection((c) => (c === "reconnecting" ? c : "connecting"));
      const current = factory.current(liveUrl(baseUrl, runId, state.lastSeq));
      ws = current;
      current.onopen = () => {
        attempt = 0;
        setConnection("live");
      };
      current.onmessage = (event) => receive(event.data);
      current.onerror = () => {}; // followed by onclose, which decides
      current.onclose = (event) => {
        if (ws === current) void closed(event.code);
      };
    }

    function online() {
      if (!ws && !stopped && !state.finished) {
        attempt = 0;
        connect();
      }
    }

    connect();
    window.addEventListener("online", online);
    return () => {
      stopped = true;
      clearTimeout(timer);
      window.removeEventListener("online", online);
      ws?.close(1000);
    };
  }, [runId, baseUrl, client, queryClient]);

  return { view, connection };
}
